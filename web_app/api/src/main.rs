mod mcp;
mod opik;

use aws_sdk_bedrockruntime::types::{
    ContentBlock, ConversationRole, ConverseOutput, InferenceConfiguration, Message, StopReason,
    SystemContentBlock, Tool, ToolConfiguration, ToolInputSchema, ToolResultBlock,
    ToolResultContentBlock, ToolResultStatus, ToolSpecification,
};
use axum::{
    extract::{Path, State},
    http::StatusCode,
    response::sse::{Event, KeepAlive, Sse},
    routing::{get, post},
    Json, Router,
};
use mcp::{doc_to_json, to_doc, McpClient};
use serde::Deserialize;
use serde_json::{json, Value};
use sqlx::{sqlite::SqliteConnectOptions, Row, SqlitePool};
use std::{collections::HashMap, convert::Infallible, str::FromStr, sync::Arc};
use tokio::sync::mpsc;
use tokio_stream::{wrappers::ReceiverStream, StreamExt};
use tower_http::services::ServeDir;

const MAX_SESSIONS: usize = 20;

#[derive(Default)]
struct Sessions {
    order: Vec<String>,
    map: HashMap<String, Vec<Message>>,
    reqs: HashMap<String, Value>,
}

struct AppState {
    bedrock: aws_sdk_bedrockruntime::Client,
    model: String,
    servers: Vec<(String, McpClient)>,
    db: SqlitePool,
    sessions: tokio::sync::Mutex<Sessions>,
    workflow: String,
    guardrails: String,
    opik: Option<Arc<opik::Opik>>,
    max_steps: usize,
    max_input_tokens: i64,
    model_result_chars: usize,
}

#[derive(Deserialize)]
struct RunReq {
    #[serde(default)]
    message: String,
    #[serde(default)]
    mode: String,
    #[serde(default)]
    session: String,
    #[serde(default)]
    requirements: Option<Value>,
}

/// Tools the API implements itself (not MCP): editing the requirements and
/// stopping at the human checkpoint.
fn builtin_specs(checkpoint: bool) -> Vec<ToolSpecification> {
    let mut v = vec![(
        "app__update_requirements",
        "Change the user's requirements when the user asks for it in chat (e.g. 'raise SL hot thrust to 52,000 lbf', 'add a point at M1.6, 50,000 ft'). Send only the fields that change; guarantee_points, if sent, replaces the whole table, so send every row. The form in the UI updates to match. Never call this on your own initiative.",
        json!({"type":"object","properties":{
            "changes":{"type":"object","description":"Fields to change: M0, altitude_ft, required_thrust_lbf, engine_type, objective, max_airflow_lbm_per_sec, max_fan_diameter_ft, Tt4_max_R, Tt7_max_R, assumptions (object), limits (object: Tt3_max_R, Pt3_max_psia, f_overall_max, nozzle_area_ratio_max, EGT_max_R), design_margins (object: thrust_pct, sfc_pct), guarantee_points (array of rows with point_id, power_setting, altitude_ft, mach, min_net_thrust_lbf, max_sfc, airflow_lbm_per_sec)"},
            "reason":{"type":"string","description":"One sentence quoting what the user asked"}},
            "required":["changes","reason"]}),
    )];
    if checkpoint {
        v.push((
            "app__request_approval",
            "Stop and ask the user to approve the proposed design. Call this once you have a design that meets the requirements, or once you have shown they cannot be met. The run ends after this call; the user answers in chat.",
            json!({"type":"object","properties":{
                "candidate":{"type":"object","description":"The proposed design: pi_c, pi_f, Tt4, Tt7, bypass_ratio"},
                "meets_all_requirements":{"type":"boolean","description":"Your verdict: true only if the latest evaluate_design of this candidate has meets_all_requirements = true. false if any requirement or limit is missed, including when no design in the design space can meet them all"},
                "off_design_meets_all_requirements":{"type":"boolean","description":"The verdict of pycycle__run_off_design (meets_all_requirements), if it ran: the fixed engine off-design at every guarantee point"},
                "binding_requirements":{"type":"array","items":{"type":"string"},"description":"The requirement(s) that limit the design, or that cannot be met (e.g. 'max fan diameter 2.5 ft', 'sls_max_ab SFC')"},
                "summary":{"type":"string","description":"2-4 sentences: what meets, what misses and by how much, what you need decided"},
                "open_issues":{"type":"array","items":{"type":"string"}}},
                "required":["candidate","meets_all_requirements","binding_requirements","summary"]}),
        ));
    }
    v.into_iter()
        .filter_map(|(n, d, sch)| {
            ToolSpecification::builder().name(n).description(d).input_schema(ToolInputSchema::Json(to_doc(&sch))).build().ok()
        })
        .collect()
}

/// Steps the workflow requires before the agent may finish with a design.
/// The prompt asks for them; this makes them binding for any model.
const REQUIRED_STEPS: [(&str, &str); 2] = [
    ("cycle__run_uncertainty", "the robustness check (workflow step 6)"),
    ("pycycle__run_off_design", "the pyCycle off-design check (workflow step 6b)"),
];
/// If the off-design tool is not connected, the design-point check stands in for it.
const FALLBACK_STEP: (&str, &str, &str) = ("pycycle__run_off_design", "pycycle__run_design_point",
    "the pyCycle design-point check (workflow step 6b)");
/// After this many refusals the run may finish anyway; the missing steps are
/// then recorded in the checkpoint instead of looping on the model's cost.
const MAX_STEP_REFUSALS: u32 = 2;

/// A tool argument may arrive as a JSON string; return it as JSON.
fn as_json(v: &Value) -> Value {
    match v {
        Value::String(s) => serde_json::from_str(s).unwrap_or(Value::Null),
        _ => v.clone(),
    }
}

/// pi_c, pi_f and Tt4 of the design a tool call or a candidate is about,
/// wherever they sit: {request:{design:{..}}}, {request:{..}}, {design:{..}} or top level.
fn design_key(v: &Value) -> Vec<(&'static str, f64)> {
    let v = as_json(v);
    let req = v.get("request").map(as_json).unwrap_or(Value::Null);
    let spots = [req.get("design").cloned(), Some(req.clone()), v.get("design").cloned(), Some(v.clone())];
    for spot in spots.into_iter().flatten() {
        let spot = as_json(&spot);
        let k: Vec<(&'static str, f64)> = ["pi_c", "pi_f", "Tt4"]
            .iter()
            .filter_map(|f| spot.get(*f).and_then(|x| x.as_f64().or_else(|| x.as_str().and_then(|s| s.parse().ok()))).map(|x| (*f, x)))
            .collect();
        if !k.is_empty() {
            return k;
        }
    }
    vec![]
}

/// True if two designs agree on every field both of them give.
fn same_design(a: &[(&str, f64)], b: &[(&str, f64)]) -> bool {
    let mut shared = 0;
    for (fa, va) in a {
        for (fb, vb) in b {
            if fa == fb {
                shared += 1;
                if (va - vb).abs() > 1e-6 * va.abs().max(1.0) {
                    return false;
                }
            }
        }
    }
    shared > 0 || a.is_empty() || b.is_empty()
}

/// Required steps not yet done in this run for `candidate` (any design if None).
/// A step whose tool is not connected (e.g. pyCycle down) is not required.
fn missing_steps(available: &HashMap<String, Registered>, called: &[(String, Value)], candidate: Option<&Value>) -> Vec<&'static str> {
    let want = candidate.map(design_key).unwrap_or_default();
    let mut steps: Vec<(&str, &str)> = REQUIRED_STEPS.to_vec();
    if !available.contains_key(FALLBACK_STEP.0) {
        steps.push((FALLBACK_STEP.1, FALLBACK_STEP.2));
    }
    steps
        .iter()
        .filter(|(tool, _)| available.contains_key(*tool))
        .filter(|(tool, _)| !called.iter().any(|(n, a)| n == tool && same_design(&design_key(a), &want)))
        .map(|(_, what)| *what)
        .collect()
}

/// DeepSeek sometimes leaks its internal tool-call markup into the text
/// ("<｜DSML｜function_calls ..."). Remove each tag up to its '>' or line end.
fn strip_tool_markup(t: &str) -> String {
    let mut out = String::with_capacity(t.len());
    let mut rest = t;
    loop {
        let open = ["<｜DSML｜", "</｜DSML｜"].iter().filter_map(|m| rest.find(m)).min();
        match open {
            None => {
                out.push_str(rest);
                break;
            }
            Some(i) => {
                out.push_str(&rest[..i]);
                let tail = &rest[i..];
                let end = tail.find(|c| c == '>' || c == '\n').map(|j| j + 1).unwrap_or(tail.len());
                rest = &tail[end..];
            }
        }
    }
    out.trim_end().to_string()
}

/// Older tool results are replaced by a short summary before each model call:
/// every step re-sends the whole history, so full old results made long runs
/// cost several times more tokens than their iterations needed.
const KEEP_FULL_RESULTS: usize = 4;
const COMPACT_MARK: &str = "[older result, shortened to save tokens";

fn short(v: &Value) -> String {
    match v {
        Value::Number(n) => n.as_f64().map(|x| if x.fract() == 0.0 { format!("{x:.0}") } else { format!("{x:.4}") }).unwrap_or_default(),
        Value::String(s) => s.chars().take(160).collect(),
        Value::Bool(b) => b.to_string(),
        Value::Null => "null".into(),
        other => other.to_string().chars().take(160).collect(),
    }
}

/// A few hundred characters that keep what later steps need from a tool result.
fn summarize_result(name: &str, text: &str) -> String {
    let v: Value = match serde_json::from_str(text) {
        Ok(v) => v,
        Err(_) => return format!("{} {COMPACT_MARK}] {}", name, text.chars().take(500).collect::<String>()),
    };
    let mut out = vec![];
    if let Some(d) = v.get("design").and_then(|d| d.as_object()) {
        let keys = ["pi_c", "pi_f", "Tt4_R", "Tt4", "bypass_ratio", "afterburner_on"];
        let parts: Vec<String> = keys.iter().filter_map(|k| d.get(*k).map(|x| format!("{k}={}", short(x)))).collect();
        if !parts.is_empty() {
            out.push(format!("design: {}", parts.join(", ")));
        }
    }
    if let Some(obj) = v.as_object() {
        for (k, x) in obj {
            let wanted = matches!(k.as_str(), "meets_all_requirements" | "non_physical" | "message" | "error"
                | "n_points" | "n_points_meeting_all" | "next_step" | "best" | "probability_meets_all"
                | "tsfc" | "specific_thrust" | "bypass_ratio" | "airflow_lbm_per_sec" | "net_thrust_lbf");
            if wanted {
                out.push(format!("{k}: {}", short(x)));
            }
        }
        if let Some(viol) = obj.get("violations").and_then(|x| x.as_array()) {
            let vs: Vec<String> = viol.iter().take(8).map(short).collect();
            out.push(format!("violations: {}", vs.join("; ")));
        }
        let points = obj.get("points").or_else(|| obj.get("requirements").and_then(|r| r.get("points")));
        if let Some(ps) = points.and_then(|x| x.as_array()) {
            let rows: Vec<String> = ps.iter().take(12).map(|p| {
                let id = p.get("point_id").map(short).unwrap_or_default();
                if let Some(e) = p.get("error") {
                    format!("{id}: {}", short(e).chars().take(80).collect::<String>())
                } else {
                    let tm = p.get("thrust_margin_pct").map(short).unwrap_or("-".into());
                    let sm = p.get("sfc_margin_pct").map(short).unwrap_or("-".into());
                    format!("{id}: thrust {tm}%, sfc {sm}%")
                }
            }).collect();
            out.push(format!("points (margins): {}", rows.join("; ")));
        }
    }
    if out.is_empty() {
        out.push(text.chars().take(500).collect());
    }
    format!("{name} {COMPACT_MARK}; call the tool again if you need the full result]\n{}", out.join("\n"))
}

/// Replace all but the last KEEP_FULL_RESULTS tool results with summaries.
fn compact_history(msgs: &mut [Message]) {
    let mut names: HashMap<String, String> = HashMap::new();
    for m in msgs.iter() {
        for b in m.content() {
            if let ContentBlock::ToolUse(tu) = b {
                names.insert(tu.tool_use_id().to_string(), tu.name().to_string());
            }
        }
    }
    let total: usize = msgs.iter().map(|m| m.content().iter().filter(|b| matches!(b, ContentBlock::ToolResult(_))).count()).sum();
    if total <= KEEP_FULL_RESULTS {
        return;
    }
    let mut to_compact = total - KEEP_FULL_RESULTS;
    for m in msgs.iter_mut() {
        if to_compact == 0 {
            break;
        }
        if !m.content().iter().any(|b| matches!(b, ContentBlock::ToolResult(_))) {
            continue;
        }
        let mut changed = false;
        let mut blocks = vec![];
        for b in m.content() {
            match b {
                ContentBlock::ToolResult(tr) if to_compact > 0 => {
                    to_compact -= 1;
                    let text: String = tr.content().iter().filter_map(|c| if let ToolResultContentBlock::Text(t) = c { Some(t.as_str()) } else { None }).collect();
                    if text.contains(COMPACT_MARK) {
                        blocks.push(b.clone());
                        continue;
                    }
                    let name = names.get(tr.tool_use_id()).cloned().unwrap_or_default();
                    let mut nb = ToolResultBlock::builder().tool_use_id(tr.tool_use_id()).content(ToolResultContentBlock::Text(summarize_result(&name, &text)));
                    if let Some(st) = tr.status() {
                        nb = nb.status(st.clone());
                    }
                    match nb.build() {
                        Ok(nb) => {
                            blocks.push(ContentBlock::ToolResult(nb));
                            changed = true;
                        }
                        Err(_) => blocks.push(b.clone()),
                    }
                }
                _ => blocks.push(b.clone()),
            }
        }
        if changed {
            if let Ok(nm) = Message::builder().role(m.role().clone()).set_content(Some(blocks)).build() {
                *m = nm;
            }
        }
    }
}

/// Add a note from the app as user text. Bedrock needs user and assistant turns
/// to alternate, so after tool results (a user turn) the note joins that turn.
fn push_user_note(msgs: &mut Vec<Message>, note: &str) -> Result<(), String> {
    if let Some(last) = msgs.last_mut() {
        if matches!(last.role(), ConversationRole::User) {
            let mut blocks = last.content().to_vec();
            blocks.push(ContentBlock::Text(note.to_string()));
            *last = Message::builder().role(ConversationRole::User).set_content(Some(blocks)).build().map_err(|e| e.to_string())?;
            return Ok(());
        }
    }
    msgs.push(Message::builder().role(ConversationRole::User).content(ContentBlock::Text(note.to_string())).build().map_err(|e| e.to_string())?);
    Ok(())
}

fn merge_requirements(cur: &mut Value, changes: &Value) {
    if !cur.is_object() {
        *cur = json!({});
    }
    if let (Some(c), Some(ch)) = (cur.as_object_mut(), changes.as_object()) {
        for (k, v) in ch {
            if k == "assumptions" || k == "limits" || k == "design_margins" {
                let a = c.entry(k.as_str()).or_insert_with(|| json!({}));
                if a.is_null() {
                    *a = json!({});
                }
                if let (Some(ao), Some(vo)) = (a.as_object_mut(), v.as_object()) {
                    for (ak, av) in vo {
                        ao.insert(ak.clone(), av.clone());
                    }
                    continue;
                }
            }
            c.insert(k.clone(), v.clone());
        }
    }
}

struct Registered {
    server: usize,
    original: String,
}

async fn registry(st: &AppState) -> (Vec<ToolSpecification>, HashMap<String, Registered>, Vec<String>) {
    let mut specs = vec![];
    let mut map = HashMap::new();
    let mut errors = vec![];
    for (i, (key, client)) in st.servers.iter().enumerate() {
        match client.list_tools().await {
            Ok(tools) => {
                for t in tools {
                    let name = format!("{}__{}", key, t.name);
                    if let Ok(spec) = ToolSpecification::builder()
                        .name(name.clone())
                        .description(t.description)
                        .input_schema(ToolInputSchema::Json(to_doc(&t.schema)))
                        .build()
                    {
                        specs.push(spec);
                        map.insert(name, Registered { server: i, original: t.name });
                    }
                }
            }
            Err(e) => errors.push(format!("{key}: {e}")),
        }
    }
    (specs, map, errors)
}

fn brief(m: Option<&Message>) -> Value {
    let Some(m) = m else { return Value::Null };
    let mut texts = vec![];
    let mut results = 0;
    for b in m.content() {
        match b {
            ContentBlock::Text(t) => texts.push(opik::cut(t, 2_000)),
            ContentBlock::ToolResult(_) => results += 1,
            _ => {}
        }
    }
    json!({"role": format!("{:?}", m.role()), "text": texts.join("\n"), "tool_results": results})
}

fn err_text<E: std::error::Error + Send + Sync + 'static>(e: E) -> String {
    format!("{}", aws_sdk_bedrockruntime::error::DisplayErrorContext(e))
}

async fn agent(st: Arc<AppState>, req: RunReq, tx: mpsc::Sender<Value>) -> Result<(), String> {
    let workflow_mode = req.mode != "free";
    let mut system = if workflow_mode { st.workflow.clone() } else { st.guardrails.clone() };
    system.push_str(
        "\n\nTool names are prefixed with their server: cycle__ (cycle analysis) and analysis__ (feasibility checks).",
    );
    let sid = if req.session.is_empty() {
        let n = std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .map(|d| d.as_nanos())
            .unwrap_or(0);
        format!("{n:x}")
    } else {
        req.session.clone()
    };
    let mut reqs: Value = {
        let g = st.sessions.lock().await;
        req.requirements.clone().or_else(|| g.reqs.get(&sid).cloned()).unwrap_or(Value::Null)
    };
    let checkpoint = workflow_mode && reqs.get("checkpoint").and_then(|v| v.as_bool()).unwrap_or(true);
    let base_text = if req.message.trim().is_empty() && workflow_mode {
        "Design an engine that meets these requirements.".to_string()
    } else {
        req.message.clone()
    };
    let user_text = if req.requirements.is_some() && !reqs.is_null() {
        format!("{base_text}\n\nREQUIREMENTS (from the form, JSON):\n{reqs}")
    } else {
        base_text.clone()
    };

    let (mut specs, map, errors) = registry(&st).await;
    if specs.is_empty() {
        return Err(format!("no MCP tools available: {}", errors.join("; ")));
    }
    specs.extend(builtin_specs(checkpoint));
    let mut tc = ToolConfiguration::builder();
    for s in specs {
        tc = tc.tools(Tool::ToolSpec(s));
    }
    let cfg = tc.build().map_err(|e| e.to_string())?;
    if !reqs.is_null() {
        let _ = tx.send(json!({"type":"requirements","data":reqs})).await;
    }

    let mut msgs: Vec<Message> = st.sessions.lock().await.map.get(&sid).cloned().unwrap_or_default();
    msgs.push(
        Message::builder()
            .role(ConversationRole::User)
            .content(ContentBlock::Text(user_text.clone()))
            .build()
            .map_err(|e| e.to_string())?,
    );
    let mut trace: Vec<Value> = vec![];
    let mut answer = String::new();
    let trace_id = opik::new_id();
    let run_start = opik::now();
    let mut spans: Vec<Value> = vec![];
    let mut input_tokens: i64 = 0;
    let mut stopped = false;
    let mut called: Vec<(String, Value)> = vec![];
    let mut step_refusals: u32 = 0;

    let mut final_turn = false;
    for _ in 0..st.max_steps {
        if input_tokens > st.max_input_tokens {
            if workflow_mode && !final_turn {
                // One last turn to finish with a verdict instead of stopping mid-run.
                final_turn = true;
                let note = if checkpoint {
                    "The run's token budget is used up. Do not call any more design or analysis tools. Call app__request_approval now with your best design so far, your verdict and the results you already have (including any off-design check); the user can choose Keep iterating."
                } else {
                    "The run's token budget is used up. Do not call any more tools. Write the final report now for your best design so far, from the results you already have."
                };
                let ev = json!({"type":"thought","text":format!("[app] {note}")});
                trace.push(ev.clone());
                let _ = tx.send(ev).await;
                push_user_note(&mut msgs, note)?;
            } else if input_tokens > st.max_input_tokens + st.max_input_tokens / 5 || !workflow_mode {
                answer = if checkpoint {
                    format!("Stopped: this run used {input_tokens} input tokens, above the {} budget, before the agent could request approval. Start a new run, or narrow the requirements.", st.max_input_tokens)
                } else {
                    format!("Stopped: this run used {input_tokens} input tokens, above the {} budget.", st.max_input_tokens)
                };
                stopped = true;
                break;
            }
        }
        compact_history(&mut msgs);
        let t0 = opik::now();
        let resp = st
            .bedrock
            .converse()
            .model_id(&st.model)
            .system(SystemContentBlock::Text(system.clone()))
            .set_messages(Some(msgs.clone()))
            .tool_config(cfg.clone())
            .inference_config(InferenceConfiguration::builder().max_tokens(4096).temperature(0.0).build())
            .send()
            .await
            .map_err(err_text)?;

        let msg = match resp.output() {
            Some(ConverseOutput::Message(m)) => m.clone(),
            _ => return Err("empty model response".into()),
        };
        if let Some(u) = resp.usage() {
            input_tokens += u.input_tokens() as i64;
            let _ = tx.send(json!({"type":"usage","input_tokens":input_tokens,"output_tokens":u.output_tokens()})).await;
        }
        if st.opik.is_some() {
            let usage = resp.usage().map(|u| (u.input_tokens(), u.output_tokens()));
            let out_text: String = msg.content().iter().filter_map(|b| if let ContentBlock::Text(t) = b { Some(t.as_str()) } else { None }).collect();
            let calls: Vec<&str> = msg.content().iter().filter_map(|b| if let ContentBlock::ToolUse(tu) = b { Some(tu.name()) } else { None }).collect();
            let input = json!({"messages": msgs.len(), "system_chars": system.len(), "last": brief(msgs.last())});
            let output = json!({"text": opik::cut(&out_text, 4_000), "tool_calls": calls, "stop_reason": format!("{:?}", resp.stop_reason())});
            spans.push(opik::llm_span(&trace_id, &st.model, &t0, &opik::now(), input, output, usage));
        }

        if !matches!(resp.stop_reason(), StopReason::ToolUse) {
            msgs.push(msg.clone());
            let evaluated = called.iter().any(|(n, _)| n == "cycle__evaluate_design");
            let missing = if workflow_mode && evaluated && !final_turn { missing_steps(&map, &called, None) } else { vec![] };
            if !missing.is_empty() && step_refusals < MAX_STEP_REFUSALS {
                step_refusals += 1;
                let note = format!("Before the final report, call {} for your best design, then write the report.", missing.join(" and "));
                let ev = json!({"type":"thought","text":format!("[app] {note}")});
                trace.push(ev.clone());
                let _ = tx.send(ev).await;
                msgs.push(Message::builder().role(ConversationRole::User).content(ContentBlock::Text(note)).build().map_err(|e| e.to_string())?);
                continue;
            }
            for b in msg.content() {
                if let ContentBlock::Text(t) = b {
                    answer.push_str(&strip_tool_markup(t));
                }
            }
            break;
        }

        msgs.push(msg.clone());
        for b in msg.content() {
            if let ContentBlock::Text(t) = b {
                let t = strip_tool_markup(t);
                if !t.trim().is_empty() {
                    let ev = json!({"type":"thought","text":t});
                    trace.push(ev.clone());
                    let _ = tx.send(ev).await;
                }
            }
        }
        let mut results = vec![];
        let mut approval: Option<Value> = None;
        for b in msg.content() {
            if let ContentBlock::ToolUse(tu) = b {
                let args = doc_to_json(tu.input());
                let ev = json!({"type":"tool_call","name":tu.name(),"args":args});
                trace.push(ev.clone());
                let _ = tx.send(ev).await;
                let ts = opik::now();
                let (ok, text) = match tu.name() {
                    n if final_turn && n != "app__request_approval" => {
                        (false, "Token budget used up: only app__request_approval can be called now (or write the final report).".to_string())
                    }
                    "app__update_requirements" => {
                        merge_requirements(&mut reqs, args.get("changes").unwrap_or(&Value::Null));
                        st.sessions.lock().await.reqs.insert(sid.clone(), reqs.clone());
                        let _ = tx.send(json!({"type":"requirements","data":reqs,"reason":args.get("reason")})).await;
                        (true, format!("Requirements updated. Current requirements: {reqs}"))
                    }
                    "app__request_approval" => {
                        let missing = missing_steps(&map, &called, args.get("candidate"));
                        if !missing.is_empty() && step_refusals < MAX_STEP_REFUSALS && !final_turn {
                            step_refusals += 1;
                            (false, format!("Not yet: first call {} for this candidate (same pi_c, pi_f, Tt4), then call app__request_approval again.", missing.join(" and ")))
                        } else {
                            let mut a = args.clone();
                            if !missing.is_empty() {
                                if let Some(o) = a.as_object_mut() {
                                    o.insert("missing_checks".into(), json!(missing));
                                }
                            }
                            approval = Some(a);
                            (true, "Approval requested. Stop here; the user will answer in chat.".to_string())
                        }
                    }
                    name => match map.get(name) {
                        Some(r) => match st.servers[r.server].1.call(&r.original, args.clone()).await {
                            Ok(t) => (true, t),
                            Err(e) => (false, e),
                        },
                        None => (false, format!("unknown tool {name}")),
                    },
                };
                if ok {
                    called.push((tu.name().to_string(), args.clone()));
                }
                if st.opik.is_some() {
                    spans.push(opik::tool_span(&trace_id, tu.name(), &ts, &opik::now(), &args, &text, ok));
                }
                let preview: String = text.chars().take(400).collect();
                let data: String = text.chars().take(200_000).collect();
                let ev = json!({"type":"tool_result","name":tu.name(),"ok":ok,"preview":preview,"args":args,"data":data});
                trace.push(ev.clone());
                let _ = tx.send(ev).await;
                let for_model: String = if text.chars().count() > st.model_result_chars {
                    let cut: String = text.chars().take(st.model_result_chars).collect();
                    format!("{cut}\n[truncated: {} more characters not shown]", text.chars().count() - st.model_result_chars)
                } else {
                    text
                };
                let block = ToolResultBlock::builder()
                    .tool_use_id(tu.tool_use_id())
                    .content(ToolResultContentBlock::Text(for_model))
                    .status(if ok { ToolResultStatus::Success } else { ToolResultStatus::Error })
                    .build()
                    .map_err(|e| e.to_string())?;
                results.push(ContentBlock::ToolResult(block));
            }
        }
        msgs.push(
            Message::builder()
                .role(ConversationRole::User)
                .set_content(Some(results))
                .build()
                .map_err(|e| e.to_string())?,
        );
        if let Some(a) = approval {
            answer = strip_tool_markup(a.get("summary").and_then(|v| v.as_str()).unwrap_or("Approval requested."));
            msgs.push(
                Message::builder()
                    .role(ConversationRole::Assistant)
                    .content(ContentBlock::Text(answer.clone()))
                    .build()
                    .map_err(|e| e.to_string())?,
            );
            let ev = json!({"type":"checkpoint","data":a});
            trace.push(ev.clone());
            let _ = tx.send(ev).await;
            stopped = true;
            break;
        }
    }

    if answer.is_empty() {
        answer = "No final answer within the step limit.".into();
    }
    let _ = stopped;
    if !matches!(msgs.last().map(|m| m.role()), Some(ConversationRole::Assistant)) {
        // keep the history valid (user/assistant alternating) for the next turn
        msgs.push(
            Message::builder()
                .role(ConversationRole::Assistant)
                .content(ContentBlock::Text(answer.clone()))
                .build()
                .map_err(|e| e.to_string())?,
        );
    }
    {
        let mut g = st.sessions.lock().await;
        if !g.map.contains_key(&sid) {
            g.order.push(sid.clone());
            if g.order.len() > MAX_SESSIONS {
                let old = g.order.remove(0);
                g.map.remove(&old);
            }
        }
        g.map.insert(sid.clone(), msgs);
        if !reqs.is_null() {
            g.reqs.insert(sid.clone(), reqs.clone());
        }
    }
    let _ = sqlx::query("INSERT INTO runs (mode, prompt, answer, trace, session, requirements) VALUES (?, ?, ?, ?, ?, ?)")
        .bind(if workflow_mode { "workflow" } else { "free" })
        .bind(&base_text)
        .bind(&answer)
        .bind(Value::Array(trace).to_string())
        .bind(&sid)
        .bind(if reqs.is_null() { None } else { Some(reqs.to_string()) })
        .execute(&st.db)
        .await;
    if let Some(o) = st.opik.clone() {
        let mode = if workflow_mode { "workflow" } else { "free" };
        let tr = o.trace(&trace_id, mode, &run_start, &opik::now(), &sid, &user_text, &answer, &st.model, None);
        tokio::spawn(async move { o.send(tr, spans).await });
    }
    let _ = tx.send(json!({"type":"answer","text":answer})).await;
    let _ = tx.send(json!({"type":"done","session":sid})).await;
    Ok(())
}

async fn run(
    State(st): State<Arc<AppState>>,
    Json(req): Json<RunReq>,
) -> Sse<impl futures::Stream<Item = Result<Event, Infallible>>> {
    let (tx, rx) = mpsc::channel::<Value>(64);
    tokio::spawn(async move {
        let (o, msg, mode, sess) = (st.opik.clone(), req.message.clone(), if req.mode == "free" { "free" } else { "workflow" }, req.session.clone());
        let (t0, model) = (opik::now(), st.model.clone());
        if let Err(e) = agent(st, req, tx.clone()).await {
            if let Some(o) = o {
                let tr = o.trace(&opik::new_id(), mode, &t0, &opik::now(), &sess, &msg, "", &model, Some(&e));
                tokio::spawn(async move { o.send(tr, vec![]).await });
            }
            let _ = tx.send(json!({"type":"error","message":e})).await;
        }
    });
    let stream = ReceiverStream::new(rx).map(|v| Ok::<_, Infallible>(Event::default().data(v.to_string())));
    Sse::new(stream).keep_alive(KeepAlive::default())
}

async fn health() -> Json<Value> {
    Json(json!({"ok": true}))
}

async fn tools(State(st): State<Arc<AppState>>) -> Json<Value> {
    let mut out = vec![];
    let mut errors = vec![];
    for (key, client) in &st.servers {
        match client.list_tools().await {
            Ok(ts) => {
                for t in ts {
                    out.push(json!({"server": key, "name": t.name, "description": t.description}));
                }
            }
            Err(e) => errors.push(format!("{key}: {e}")),
        }
    }
    Json(json!({"tools": out, "errors": errors, "model": st.model}))
}

async fn list_runs(State(st): State<Arc<AppState>>) -> Json<Value> {
    let rows = sqlx::query("SELECT id, created, mode, prompt, session, requirements FROM runs ORDER BY id DESC LIMIT 20")
        .fetch_all(&st.db)
        .await
        .unwrap_or_default();
    let v: Vec<Value> = rows
        .iter()
        .map(|r| json!({"id": r.get::<i64,_>("id"), "created": r.get::<String,_>("created"),
                        "mode": r.get::<String,_>("mode"), "prompt": r.get::<String,_>("prompt"),
                        "session": r.get::<Option<String>,_>("session"),
                        "requirements": r.get::<Option<String>,_>("requirements").and_then(|s| serde_json::from_str::<Value>(&s).ok())}))
        .collect();
    Json(json!({"runs": v}))
}

async fn get_run(State(st): State<Arc<AppState>>, Path(id): Path<i64>) -> Result<Json<Value>, StatusCode> {
    let r = sqlx::query("SELECT id, created, mode, prompt, answer, trace, session, requirements FROM runs WHERE id = ?")
        .bind(id)
        .fetch_optional(&st.db)
        .await
        .map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?
        .ok_or(StatusCode::NOT_FOUND)?;
    let trace: Value = serde_json::from_str(&r.get::<String, _>("trace")).unwrap_or(Value::Null);
    Ok(Json(json!({"id": r.get::<i64,_>("id"), "created": r.get::<String,_>("created"),
        "mode": r.get::<String,_>("mode"), "prompt": r.get::<String,_>("prompt"),
        "answer": r.get::<String,_>("answer"), "trace": trace,
        "session": r.get::<Option<String>,_>("session"),
        "requirements": r.get::<Option<String>,_>("requirements").and_then(|s| serde_json::from_str::<Value>(&s).ok())})))
}

#[tokio::main]
async fn main() {
    let env = |k: &str, d: &str| std::env::var(k).unwrap_or_else(|_| d.to_string());
    let servers: Vec<(String, McpClient)> = env(
        "MCP_SERVERS",
        "cycle=http://cycle:9001/mcp,analysis=http://analysis:9002/mcp,pycycle=http://pycycle:9003/mcp",
    )
    .split(',')
    .filter_map(|p| p.split_once('='))
    .map(|(k, u)| (k.trim().to_string(), McpClient::new(u.trim().to_string())))
    .collect();

    let db_path = env("DB_PATH", "/data/turbofan.db");
    let opts = SqliteConnectOptions::from_str(&format!("sqlite://{db_path}"))
        .expect("bad DB_PATH")
        .create_if_missing(true);
    let db = SqlitePool::connect_with(opts).await.expect("db");
    sqlx::query(
        "CREATE TABLE IF NOT EXISTS runs (id INTEGER PRIMARY KEY AUTOINCREMENT,
         created TEXT DEFAULT CURRENT_TIMESTAMP, mode TEXT, prompt TEXT, answer TEXT, trace TEXT)",
    )
    .execute(&db)
    .await
    .expect("migrate");
    let _ = sqlx::query("ALTER TABLE runs ADD COLUMN session TEXT").execute(&db).await;
    let _ = sqlx::query("ALTER TABLE runs ADD COLUMN requirements TEXT").execute(&db).await;

    let cfg = aws_config::load_defaults(aws_config::BehaviorVersion::latest()).await;
    let st = Arc::new(AppState {
        bedrock: aws_sdk_bedrockruntime::Client::new(&cfg),
        model: env("BEDROCK_MODEL", "us.anthropic.claude-sonnet-4-6"),
        servers,
        db,
        sessions: Default::default(),
        workflow: std::fs::read_to_string(env("PROMPT_DIR", "/app/prompts") + "/workflow.txt").unwrap_or_default(),
        guardrails: std::fs::read_to_string(env("PROMPT_DIR", "/app/prompts") + "/guardrails.txt").unwrap_or_default(),
        opik: opik::Opik::from_env().map(Arc::new),
        max_steps: env("MAX_STEPS", "40").parse().unwrap_or(40),
        max_input_tokens: env("MAX_RUN_INPUT_TOKENS", "1000000").parse().unwrap_or(1_000_000),
        model_result_chars: env("MODEL_RESULT_CHARS", "16000").parse().unwrap_or(16_000),
    });

    let app = Router::new()
        .route("/api/health", get(health))
        .route("/api/tools", get(tools))
        .route("/api/runs", post(run).get(list_runs))
        .route("/api/runs/{id}", get(get_run))
        .fallback_service(ServeDir::new(env("STATIC_DIR", "/app/static")))
        .with_state(st);

    let listener = tokio::net::TcpListener::bind("0.0.0.0:8080").await.expect("bind");
    axum::serve(listener, app).await.expect("serve");
}

#[cfg(test)]
mod tests {
    use super::*;

    fn tools(names: &[&str]) -> HashMap<String, Registered> {
        names.iter().map(|n| (n.to_string(), Registered { server: 0, original: n.to_string() })).collect()
    }

    fn tool_round(id: &str, name: &str, result: &str) -> (Message, Message) {
        use aws_sdk_bedrockruntime::types::ToolUseBlock;
        let tu = ToolUseBlock::builder().tool_use_id(id).name(name).input(aws_smithy_types::Document::Null).build().unwrap();
        let a = Message::builder().role(ConversationRole::Assistant).content(ContentBlock::ToolUse(tu)).build().unwrap();
        let tr = ToolResultBlock::builder().tool_use_id(id).content(ToolResultContentBlock::Text(result.into())).status(ToolResultStatus::Success).build().unwrap();
        let u = Message::builder().role(ConversationRole::User).content(ContentBlock::ToolResult(tr)).build().unwrap();
        (a, u)
    }

    fn result_text(m: &Message) -> String {
        m.content().iter().filter_map(|b| if let ContentBlock::ToolResult(tr) = b {
            Some(tr.content().iter().filter_map(|c| if let ToolResultContentBlock::Text(t) = c { Some(t.clone()) } else { None }).collect::<String>())
        } else { None }).collect()
    }

    #[test]
    fn compacts_all_but_the_last_results() {
        let eval = json!({"design": {"pi_c": 30, "pi_f": 3.9, "Tt4_R": 3200, "bypass_ratio": 2.11},
            "meets_all_requirements": false, "violations": ["min_nonaugmented_SL_std: SFC"],
            "requirements": {"points": [{"point_id": "p1", "thrust_margin_pct": 1.6, "sfc_margin_pct": -15.1}]},
            "stations": vec![json!({"x": "y"}); 300]}).to_string();
        let mut msgs = vec![Message::builder().role(ConversationRole::User).content(ContentBlock::Text("go".into())).build().unwrap()];
        for i in 0..6 {
            let (a, u) = tool_round(&format!("t{i}"), "cycle__evaluate_design", &eval);
            msgs.push(a);
            msgs.push(u);
        }
        compact_history(&mut msgs);
        let texts: Vec<String> = msgs.iter().map(result_text).filter(|t| !t.is_empty()).collect();
        assert_eq!(texts.len(), 6);
        for t in &texts[..2] {
            assert!(t.contains(COMPACT_MARK) && t.contains("pi_c=30") && t.contains("p1: thrust 1.6000%, sfc -15.1000%"));
            assert!(t.len() < 800, "summary too long: {}", t.len());
        }
        for t in &texts[2..] {
            assert_eq!(t, &eval);
        }
        compact_history(&mut msgs);                       // idempotent
        assert_eq!(msgs.iter().map(result_text).filter(|t| t.contains(COMPACT_MARK)).count(), 2);
    }

    #[test]
    fn note_joins_a_trailing_user_turn() {
        let (a, u) = tool_round("t0", "x", "{}");
        let mut msgs = vec![a, u];
        push_user_note(&mut msgs, "budget").unwrap();
        assert_eq!(msgs.len(), 2);
        assert_eq!(msgs[1].content().len(), 2);
        msgs.push(Message::builder().role(ConversationRole::Assistant).content(ContentBlock::Text("ok".into())).build().unwrap());
        push_user_note(&mut msgs, "again").unwrap();
        assert_eq!(msgs.len(), 4);
    }

    #[test]
    fn strips_leaked_tool_markup() {
        assert_eq!(strip_tool_markup("Let me map it. <｜DSML｜function_calls"), "Let me map it.");
        assert_eq!(strip_tool_markup("a <｜DSML｜invoke name=\"x\">b</｜DSML｜invoke> c"), "a b c");
        assert_eq!(strip_tool_markup("plain text"), "plain text");
    }

    #[test]
    fn design_key_finds_nested_and_string_args() {
        let a = json!({"request": {"design": {"pi_c": 30, "pi_f": 3.9, "Tt4": 3200}}});
        assert_eq!(design_key(&a).len(), 3);
        let b = json!({"request": "{\"pi_c\": 30, \"pi_f\": 3.9, \"Tt4\": 3200}"});
        assert!(same_design(&design_key(&a), &design_key(&b)));
        let c = json!({"pi_c": 20, "pi_f": 3.9});
        assert!(!same_design(&design_key(&a), &design_key(&c)));
    }

    #[test]
    fn requires_steps_for_the_candidate_only_when_tools_exist() {
        let avail = tools(&["cycle__run_uncertainty", "pycycle__run_off_design", "cycle__evaluate_design"]);
        let cand = json!({"pi_c": 30, "pi_f": 3.9, "Tt4": 3200});
        assert_eq!(missing_steps(&avail, &[], Some(&cand)).len(), 2);
        let called = vec![
            ("cycle__run_uncertainty".to_string(), json!({"request": {"design": {"pi_c": 30, "pi_f": 3.9, "Tt4": 3200}}})),
            ("pycycle__run_off_design".to_string(), json!({"request": {"design": {"pi_c": 20, "pi_f": 3.0, "Tt4": 3200}}})),
        ];
        // uncertainty done for this design; off-design ran for another design
        assert_eq!(missing_steps(&avail, &called, Some(&cand)), vec!["the pyCycle off-design check (workflow step 6b)"]);
        // only the design-point tool connected: it is required instead
        let dp_only = tools(&["cycle__run_uncertainty", "pycycle__run_design_point"]);
        assert_eq!(missing_steps(&dp_only, &called, Some(&cand)), vec!["the pyCycle design-point check (workflow step 6b)"]);
        // pyCycle not connected: not required
        let no_pyc = tools(&["cycle__run_uncertainty"]);
        assert!(missing_steps(&no_pyc, &called, Some(&cand)).is_empty());
    }
}

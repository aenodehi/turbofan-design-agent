mod mcp;
mod opik;

use aws_sdk_bedrockruntime::types::{
    CachePointBlock, CachePointType, ContentBlock, ConversationRole, ConverseOutput, InferenceConfiguration, Message, StopReason,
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
    prompt_cache: bool,
    compact_results: bool,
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

fn cache_point() -> Option<CachePointBlock> {
    CachePointBlock::builder().r#type(CachePointType::Default).build().ok()
}

/// What the model sees of a tool result. The UI and the trace keep the full
/// result; the model gets evaluate_design without the station table, the
/// flowpath layout, per-point flight conditions and long notes, which it does
/// not need to reason or report (about 60% fewer tokens per evaluation).
fn compact_for_model(tool: &str, text: &str) -> String {
    if !tool.ends_with("evaluate_design") {
        return text.to_string();
    }
    let Ok(mut v) = serde_json::from_str::<Value>(text) else { return text.to_string() };
    if let Some(o) = v.as_object_mut() {
        o.remove("stations");
        o.remove("method_note");
        if let Some(fp) = o.get_mut("flowpath").and_then(|x| x.as_object_mut()) {
            fp.remove("layout");
            fp.remove("areas_ft2");
        }
        if let Some(c) = o.get_mut("conservation").and_then(|x| x.as_object_mut()) {
            c.remove("checks");
        }
        if let Some(pts) = o.get_mut("requirements").and_then(|r| r.get_mut("points")).and_then(|p| p.as_array_mut()) {
            for p in pts.iter_mut().filter_map(|p| p.as_object_mut()) {
                p.remove("condition");
                p.remove("realism");
                p.remove("specific_thrust");
            }
        }
        o.insert("note".into(), json!("Compact view for the agent; the UI shows the full result (stations, layout)."));
    }
    v.to_string()
}

/// Tools the API implements itself (not MCP): editing the requirements and
/// stopping at the human checkpoint.
fn builtin_specs(checkpoint: bool) -> Vec<ToolSpecification> {
    let mut v = vec![(
        "app__update_requirements",
        "Change the user's requirements when the user asks for it in chat (e.g. 'raise SL hot thrust to 52,000 lbf', 'add a point at M1.6, 50,000 ft'). Send only the fields that change; guarantee_points, if sent, replaces the whole table, so send every row. The form in the UI updates to match. Never call this on your own initiative.",
        json!({"type":"object","properties":{
            "changes":{"type":"object","description":"Fields to change: M0, altitude_ft, required_thrust_lbf, engine_type, objective, max_airflow_lbm_per_sec, max_fan_diameter_ft, Tt4_max_R, Tt7_max_R, assumptions (object), limits (object: Tt3_max_R, Pt3_max_psia, f_overall_max, nozzle_area_ratio_max), design_margins (object: thrust_pct, sfc_pct), guarantee_points (array of rows with point_id, power_setting, altitude_ft, mach, min_net_thrust_lbf, max_sfc, airflow_lbm_per_sec)"},
            "reason":{"type":"string","description":"One sentence quoting what the user asked"}},
            "required":["changes","reason"]}),
    )];
    if checkpoint {
        v.push((
            "app__request_approval",
            "Stop and ask the user to approve the proposed design. Call this once you have a design that meets the requirements, or once you have shown they cannot be met. The run ends after this call; the user answers in chat.",
            json!({"type":"object","properties":{
                "candidate":{"type":"object","description":"The proposed design: pi_c, pi_f, Tt4, Tt7, bypass_ratio"},
                "summary":{"type":"string","description":"2-4 sentences: what meets, what misses and by how much, what you need decided"},
                "open_issues":{"type":"array","items":{"type":"string"}}},
                "required":["candidate","summary"]}),
        ));
    }
    v.into_iter()
        .filter_map(|(n, d, sch)| {
            ToolSpecification::builder().name(n).description(d).input_schema(ToolInputSchema::Json(to_doc(&sch))).build().ok()
        })
        .collect()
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
    if st.prompt_cache {
        if let Some(cp) = cache_point() {
            tc = tc.tools(Tool::CachePoint(cp));
        }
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
    let mut cache_read: i64 = 0;
    let mut cache_write: i64 = 0;
    let mut output_tokens: i64 = 0;
    let mut stopped = false;

    for _ in 0..st.max_steps {
        if input_tokens > st.max_input_tokens {
            answer = format!("Stopped: this run used {input_tokens} input tokens, above the {} budget. Ask me to continue if you want more iterations.", st.max_input_tokens);
            stopped = true;
            break;
        }
        let t0 = opik::now();
        // With caching: cache the system prompt and tools, and mark the end of
        // the conversation so the next call reads everything before it from
        // the cache (billed at about a tenth of the input price).
        let mut send_msgs = msgs.clone();
        let mut req = st.bedrock.converse().model_id(&st.model).system(SystemContentBlock::Text(system.clone()));
        if st.prompt_cache {
            if let Some(cp) = cache_point() {
                req = req.system(SystemContentBlock::CachePoint(cp.clone()));
                if let Some(last) = send_msgs.pop() {
                    let mut content = last.content().to_vec();
                    content.push(ContentBlock::CachePoint(cp));
                    let rebuilt = Message::builder().role(last.role().clone()).set_content(Some(content)).build();
                    send_msgs.push(rebuilt.unwrap_or(last));
                }
            }
        }
        let resp = req
            .set_messages(Some(send_msgs))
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
            let r = u.cache_read_input_tokens().unwrap_or(0) as i64;
            let w = u.cache_write_input_tokens().unwrap_or(0) as i64;
            // budget counts every input token, cached or not
            input_tokens += u.input_tokens() as i64 + r + w;
            cache_read += r;
            cache_write += w;
            output_tokens += u.output_tokens() as i64;
            let _ = tx
                .send(json!({"type":"usage","input_tokens":input_tokens,"uncached_input_tokens":input_tokens - cache_read - cache_write,
                             "cache_read_tokens":cache_read,"cache_write_tokens":cache_write,"output_tokens":output_tokens}))
                .await;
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
            for b in msg.content() {
                if let ContentBlock::Text(t) = b {
                    answer.push_str(t);
                }
            }
            break;
        }

        msgs.push(msg.clone());
        for b in msg.content() {
            if let ContentBlock::Text(t) = b {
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
                    "app__update_requirements" => {
                        merge_requirements(&mut reqs, args.get("changes").unwrap_or(&Value::Null));
                        st.sessions.lock().await.reqs.insert(sid.clone(), reqs.clone());
                        let _ = tx.send(json!({"type":"requirements","data":reqs,"reason":args.get("reason")})).await;
                        (true, format!("Requirements updated. Current requirements: {reqs}"))
                    }
                    "app__request_approval" => {
                        approval = Some(args.clone());
                        (true, "Approval requested. Stop here; the user will answer in chat.".to_string())
                    }
                    name => match map.get(name) {
                        Some(r) => match st.servers[r.server].1.call(&r.original, args.clone()).await {
                            Ok(t) => (true, t),
                            Err(e) => (false, e),
                        },
                        None => (false, format!("unknown tool {name}")),
                    },
                };
                if st.opik.is_some() {
                    spans.push(opik::tool_span(&trace_id, tu.name(), &ts, &opik::now(), &args, &text, ok));
                }
                let preview: String = text.chars().take(400).collect();
                let data: String = text.chars().take(200_000).collect();
                let ev = json!({"type":"tool_result","name":tu.name(),"ok":ok,"preview":preview,"args":args,"data":data});
                trace.push(ev.clone());
                let _ = tx.send(ev).await;
                let text = if st.compact_results && ok { compact_for_model(tu.name(), &text) } else { text };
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
            answer = a.get("summary").and_then(|v| v.as_str()).unwrap_or("Approval requested.").to_string();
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
    Json(json!({"tools": out, "errors": errors}))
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
        "cycle=http://cycle:9001/mcp,analysis=http://analysis:9002/mcp",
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
        max_input_tokens: env("MAX_RUN_INPUT_TOKENS", "800000").parse().unwrap_or(800_000),
        model_result_chars: env("MODEL_RESULT_CHARS", "16000").parse().unwrap_or(16_000),
        // Bedrock prompt caching: only Anthropic Claude and Amazon Nova models support it.
        prompt_cache: match env("PROMPT_CACHE", "auto").as_str() {
            "on" | "true" | "1" => true,
            "off" | "false" | "0" => false,
            _ => {
                let m = env("BEDROCK_MODEL", "us.anthropic.claude-sonnet-4-6");
                m.contains("anthropic") || m.contains("nova")
            }
        },
        compact_results: env("COMPACT_TOOL_RESULTS", "on") != "off",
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

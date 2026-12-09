//! Optional Opik tracing over the REST API. Active only when OPIK_API_KEY is set.
//! One trace per run, one span per Bedrock call and per tool call. Fire-and-forget:
//! a failure to reach Opik is logged and never affects a run.
use serde_json::{json, Value};

pub struct Opik {
    http: reqwest::Client,
    base: String,
    key: String,
    workspace: String,
    project: String,
}

pub fn now() -> String {
    chrono::Utc::now().to_rfc3339_opts(chrono::SecondsFormat::Millis, true)
}

pub fn new_id() -> String {
    uuid::Uuid::now_v7().to_string()
}

pub fn cut(s: &str, n: usize) -> String {
    if s.chars().count() <= n {
        s.to_string()
    } else {
        let mut t: String = s.chars().take(n).collect();
        t.push_str(" …[truncated]");
        t
    }
}

pub fn llm_span(trace_id: &str, model: &str, start: &str, end: &str, input: Value, output: Value, usage: Option<(i32, i32)>) -> Value {
    let mut v = json!({
        "id": new_id(), "trace_id": trace_id, "name": "bedrock.converse", "type": "llm",
        "start_time": start, "end_time": end, "input": input, "output": output,
        "model": model, "provider": "bedrock"
    });
    if let Some((i, o)) = usage {
        v["usage"] = json!({"prompt_tokens": i, "completion_tokens": o, "total_tokens": i + o});
    }
    v
}

pub fn tool_span(trace_id: &str, name: &str, start: &str, end: &str, args: &Value, result: &str, ok: bool) -> Value {
    let mut v = json!({
        "id": new_id(), "trace_id": trace_id, "name": name, "type": "tool",
        "start_time": start, "end_time": end,
        "input": args, "output": {"result": cut(result, 20_000), "ok": ok}
    });
    if !ok {
        v["error_info"] = json!({"exception_type": "ToolError", "traceback": cut(result, 4_000)});
    }
    v
}

impl Opik {
    pub fn from_env() -> Option<Opik> {
        let key = std::env::var("OPIK_API_KEY").ok().filter(|s| !s.trim().is_empty());
        let Some(key) = key else {
            println!("Opik tracing: off (OPIK_API_KEY not set)");
            return None;
        };
        let get = |k: &str, d: &str| std::env::var(k).ok().filter(|s| !s.trim().is_empty()).unwrap_or_else(|| d.to_string());
        let o = Opik {
            http: reqwest::Client::builder().timeout(std::time::Duration::from_secs(15)).build().ok()?,
            base: get("OPIK_URL_OVERRIDE", "https://www.comet.com/opik/api").trim_end_matches('/').to_string(),
            key: key.trim().to_string(),
            workspace: get("OPIK_WORKSPACE", ""),
            project: get("OPIK_PROJECT_NAME", "turbofan-web"),
        };
        println!("Opik tracing: on (project '{}', {})", o.project, o.base);
        Some(o)
    }

    #[allow(clippy::too_many_arguments)]
    pub fn trace(&self, id: &str, mode: &str, start: &str, end: &str, session: &str, input: &str, output: &str, model: &str, error: Option<&str>) -> Value {
        let mut v = json!({
            "id": id, "project_name": self.project, "name": format!("turbofan-{mode}"),
            "start_time": start, "end_time": end, "thread_id": session,
            "input": {"message": cut(input, 8_000)}, "output": {"answer": cut(output, 20_000)},
            "metadata": {"mode": mode, "model": model, "app": "turbofan-web"},
            "tags": ["turbofan", mode]
        });
        if let Some(e) = error {
            v["error_info"] = json!({"exception_type": "RunError", "traceback": cut(e, 4_000)});
        }
        v
    }

    async fn post(&self, path: &str, body: Value) {
        let mut r = self.http.post(format!("{}{}", self.base, path)).header("authorization", &self.key).json(&body);
        if !self.workspace.is_empty() {
            r = r.header("Comet-Workspace", &self.workspace);
        }
        match r.send().await {
            Ok(resp) if resp.status().is_success() => {}
            Ok(resp) => {
                let st = resp.status();
                let t = resp.text().await.unwrap_or_default();
                eprintln!("opik: {path} -> {st}: {}", cut(&t, 300));
            }
            Err(e) => eprintln!("opik: {path} failed: {e}"),
        }
    }

    pub async fn send(&self, mut trace: Value, mut spans: Vec<Value>) {
        // The project name travels with every item.
        for s in spans.iter_mut() {
            s["project_name"] = json!(self.project);
        }
        trace["project_name"] = json!(self.project);
        self.post("/v1/private/traces/batch", json!({"traces": [trace]})).await;
        if !spans.is_empty() {
            self.post("/v1/private/spans/batch", json!({"spans": spans})).await;
        }
    }
}

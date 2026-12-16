use aws_smithy_types::{Document, Number};
use serde_json::{json, Value};
use std::time::Duration;
use tokio::sync::Mutex;

const PROTOCOL: &str = "2025-03-26";

pub struct ToolInfo {
    pub name: String,
    pub description: String,
    pub schema: Value,
}

pub struct McpClient {
    http: reqwest::Client,
    url: String,
    session: Mutex<Option<String>>,
}

impl McpClient {
    pub fn new(url: String) -> Self {
        Self { http: reqwest::Client::new(), url, session: Mutex::new(None) }
    }

    async fn send(&self, body: &Value, sid: &str) -> Result<(Option<String>, String), String> {
        let mut req = self
            .http
            .post(&self.url)
            .header("Accept", "application/json, text/event-stream")
            .timeout(Duration::from_secs(360)) // pyCycle off-design can take a few minutes
            .json(body);
        if !sid.is_empty() {
            req = req.header("mcp-session-id", sid).header("mcp-protocol-version", PROTOCOL);
        }
        let resp = req.send().await.map_err(|e| err_chain(&e))?;
        let status = resp.status();
        let hdr = resp
            .headers()
            .get("mcp-session-id")
            .and_then(|v| v.to_str().ok())
            .map(String::from);
        let text = resp.text().await.map_err(|e| err_chain(&e))?;
        if !status.is_success() {
            return Err(format!("MCP HTTP {status}: {text}"));
        }
        Ok((hdr, text))
    }

    async fn ensure_session(&self) -> Result<String, String> {
        let mut g = self.session.lock().await;
        if let Some(s) = g.as_ref() {
            return Ok(s.clone());
        }
        let init = json!({
            "jsonrpc": "2.0", "id": 0, "method": "initialize",
            "params": {
                "protocolVersion": PROTOCOL,
                "capabilities": {},
                "clientInfo": { "name": "turbofan-api", "version": "0.1.0" }
            }
        });
        let (hdr, _) = self.send(&init, "").await?;
        let sid = hdr.unwrap_or_default();
        let note = json!({ "jsonrpc": "2.0", "method": "notifications/initialized" });
        self.send(&note, &sid).await?;
        *g = Some(sid.clone());
        Ok(sid)
    }

    fn parse(text: &str) -> Result<Value, String> {
        let t = text.trim_start();
        let candidates: Vec<String> = if t.starts_with('{') {
            vec![t.to_string()]
        } else {
            text.lines()
                .filter_map(|l| l.strip_prefix("data:"))
                .map(|s| s.trim().to_string())
                .collect()
        };
        for c in candidates {
            if let Ok(v) = serde_json::from_str::<Value>(&c) {
                if v.get("result").is_some() || v.get("error").is_some() {
                    if let Some(e) = v.get("error") {
                        return Err(e.to_string());
                    }
                    return Ok(v["result"].clone());
                }
            }
        }
        Err("no JSON-RPC result in MCP response".into())
    }

    async fn rpc(&self, method: &str, params: Value) -> Result<Value, String> {
        let body = json!({ "jsonrpc": "2.0", "id": 1, "method": method, "params": params });
        let mut last = String::new();
        for _ in 0..2 {
            let sid = match self.ensure_session().await {
                Ok(s) => s,
                Err(e) => { last = e; continue; }
            };
            match self.send(&body, &sid).await {
                Ok((_, text)) => return Self::parse(&text),
                Err(e) => {
                    last = e;
                    *self.session.lock().await = None;
                }
            }
        }
        Err(last)
    }

    pub async fn list_tools(&self) -> Result<Vec<ToolInfo>, String> {
        let r = self.rpc("tools/list", json!({})).await?;
        Ok(r["tools"]
            .as_array()
            .cloned()
            .unwrap_or_default()
            .iter()
            .map(|t| ToolInfo {
                name: t["name"].as_str().unwrap_or("").to_string(),
                description: t["description"].as_str().unwrap_or("").to_string(),
                schema: t["inputSchema"].clone(),
            })
            .collect())
    }

    pub async fn call(&self, name: &str, args: Value) -> Result<String, String> {
        let r = self.rpc("tools/call", json!({ "name": name, "arguments": args })).await?;
        let out: Vec<String> = r["content"]
            .as_array()
            .cloned()
            .unwrap_or_default()
            .iter()
            .filter_map(|c| c["text"].as_str().map(String::from))
            .collect();
        let out = out.join("\n");
        if r["isError"].as_bool().unwrap_or(false) { Err(out) } else { Ok(out) }
    }
}

pub fn to_doc(v: &Value) -> Document {
    match v {
        Value::Null => Document::Null,
        Value::Bool(b) => Document::Bool(*b),
        Value::Number(n) => {
            if let Some(i) = n.as_u64() {
                Document::Number(Number::PosInt(i))
            } else if let Some(i) = n.as_i64() {
                Document::Number(Number::NegInt(i))
            } else {
                Document::Number(Number::Float(n.as_f64().unwrap_or(0.0)))
            }
        }
        Value::String(s) => Document::String(s.clone()),
        Value::Array(a) => Document::Array(a.iter().map(to_doc).collect()),
        Value::Object(o) => Document::Object(o.iter().map(|(k, v)| (k.clone(), to_doc(v))).collect()),
    }
}

pub fn doc_to_json(d: &Document) -> Value {
    match d {
        Document::Null => Value::Null,
        Document::Bool(b) => json!(b),
        Document::Number(n) => match n {
            Number::PosInt(i) => json!(i),
            Number::NegInt(i) => json!(i),
            Number::Float(f) => json!(f),
        },
        Document::String(s) => json!(s),
        Document::Array(a) => Value::Array(a.iter().map(doc_to_json).collect()),
        Document::Object(o) => Value::Object(o.iter().map(|(k, v)| (k.clone(), doc_to_json(v))).collect()),
    }
}

/// reqwest's own message ("error decoding response body") hides the cause;
/// add the chain of sources and say so when it was a timeout.
fn err_chain(e: &reqwest::Error) -> String {
    use std::error::Error;
    let mut s = e.to_string();
    let mut src = e.source();
    while let Some(x) = src {
        s.push_str(": ");
        s.push_str(&x.to_string());
        src = x.source();
    }
    if e.is_timeout() {
        s.push_str(" (the tool did not answer within 360 s)");
    }
    s
}

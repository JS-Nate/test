import { useEffect, useMemo, useState } from "react";

const STATE_URL = "http://localhost:8000/state";
const CAMERA_JPEG_URL = "http://localhost:8000/camera/latest.jpg";
const SESSION_STATUS_URL = "http://localhost:8000/session/status";
const SESSION_START_URL = "http://localhost:8000/session/start";
const SESSION_STOP_URL = "http://localhost:8000/session/stop";

function ageSeconds(tsIso) {
  if (!tsIso) return null;
  const t = Date.parse(tsIso);
  if (Number.isNaN(t)) return null;
  return (Date.now() - t) / 1000.0;
}

function fmt(v) {
  if (v === null || v === undefined) return "—";
  if (typeof v === "number") return Number.isFinite(v) ? v.toString() : "—";
  return String(v);
}

function StatusDot({ live }) {
  return (
    <span style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
      <span style={{
        width: 7, height: 7, borderRadius: "50%",
        background: live ? "#00e5a0" : "#ff4444",
        boxShadow: live ? "0 0 6px #00e5a0aa" : "0 0 6px #ff4444aa",
        display: "inline-block",
        animation: live ? "pulse 2s infinite" : "none",
      }} />
      <span style={{
        fontSize: 10, fontFamily: "'DM Mono', 'Courier New', monospace",
        letterSpacing: "0.08em", color: live ? "#00e5a0" : "#ff4444",
        fontWeight: 600, textTransform: "uppercase",
      }}>
        {live ? "Live" : "Stale"}
      </span>
    </span>
  );
}

function Card({ title, stale, children, accent }) {
  return (
    <div style={{
      background: "linear-gradient(145deg, #141820, #0f1318)",
      border: `1px solid ${stale ? "#3a1a1a" : "#1e2530"}`,
      borderTop: `2px solid ${accent || (stale ? "#ff444433" : "#00e5a022")}`,
      borderRadius: 12, padding: "18px 20px",
      position: "relative", overflow: "hidden",
      transition: "border-color 0.3s, box-shadow 0.3s",
      boxShadow: stale ? "0 2px 20px rgba(255,68,68,0.04)" : "0 2px 20px rgba(0,229,160,0.04)",
    }}>
      <div style={{
        position: "absolute", top: 0, right: 0, width: 60, height: 60,
        background: `radial-gradient(circle at top right, ${accent || "#00e5a0"}08, transparent 70%)`,
        pointerEvents: "none",
      }} />
      <div style={{
        display: "flex", justifyContent: "space-between", alignItems: "center",
        marginBottom: 14, paddingBottom: 12, borderBottom: "1px solid #1e2530",
      }}>
        <h3 style={{
          margin: 0, fontSize: 11, fontFamily: "'DM Mono', 'Courier New', monospace",
          fontWeight: 600, letterSpacing: "0.12em", textTransform: "uppercase", color: "#8899aa",
        }}>
          {title}
        </h3>
        <StatusDot live={!stale} />
      </div>
      <div>{children}</div>
    </div>
  );
}

function KV({ k, v }) {
  const displayV = fmt(v);
  const isEmpty = displayV === "—";
  return (
    <div style={{
      display: "flex", justifyContent: "space-between", alignItems: "center",
      gap: 12, padding: "5px 0", borderBottom: "1px solid #141820",
    }}>
      <div style={{
        fontSize: 11, color: "#4a5568", fontFamily: "'DM Mono', 'Courier New', monospace",
        letterSpacing: "0.04em", textTransform: "lowercase",
      }}>
        {k}
      </div>
      <div style={{
        fontSize: 12, fontFamily: "'DM Mono', 'Courier New', monospace",
        color: isEmpty ? "#2a3545" : "#c8d8e8",
        fontWeight: isEmpty ? 400 : 500, letterSpacing: "0.02em",
      }}>
        {displayV}
      </div>
    </div>
  );
}

export default function App() {
  const [modules, setModules] = useState({});
  const [connected, setConnected] = useState(false);
  const [lastMsgAt, setLastMsgAt] = useState(null);
  const [tick, setTick] = useState(0);

  const [sessionName, setSessionName] = useState("");
  const [sessionStatus, setSessionStatus] = useState({
    active: false, session_name: null, started_at: null, rows_buffered: 0,
  });
  const [sessionBusy, setSessionBusy] = useState(false);
  const [sessionMsg, setSessionMsg] = useState("");

  useEffect(() => {
    const id = setInterval(() => setTick(t => t + 1), 1000);
    return () => clearInterval(id);
  }, []);

  useEffect(() => {
    let cancelled = false;
    async function fetchState() {
      try {
        const res = await fetch(STATE_URL, { cache: "no-store" });
        const data = await res.json();
        if (!cancelled) {
          setModules(data.modules || {});
          setLastMsgAt(Date.now());
          setConnected(true);
        }
      } catch {
        if (!cancelled) setConnected(false);
      }
    }
    fetchState();
    const id = setInterval(fetchState, 500);
    return () => { cancelled = true; clearInterval(id); };
  }, []);

  async function fetchSessionStatus() {
    try {
      const res = await fetch(SESSION_STATUS_URL);
      const data = await res.json();
      setSessionStatus(data);
    } catch { /* ignore */ }
  }

  useEffect(() => {
    fetchSessionStatus();
    const id = setInterval(fetchSessionStatus, 2000);
    return () => clearInterval(id);
  }, []);

  async function handleStartSession() {
    const trimmed = sessionName.trim();
    if (!trimmed) { setSessionMsg("Please enter a CSV file name."); return; }
    setSessionBusy(true);
    setSessionMsg("");
    try {
      const res = await fetch(SESSION_START_URL, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ session_name: trimmed }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Failed to start session.");
      setSessionMsg(`Recording started: ${data.session_name}`);
      setSessionStatus(data);
    } catch (err) {
      setSessionMsg(err.message || "Failed to start session.");
    } finally {
      setSessionBusy(false);
      fetchSessionStatus();
    }
  }

  async function handleStopSession() {
    setSessionBusy(true);
    setSessionMsg("");
    try {
      const res = await fetch(SESSION_STOP_URL, { method: "POST" });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Failed to stop session.");
      setSessionMsg(`Saved ${data.row_count} rows → ${data.file_path}`);
      setSessionStatus({ active: false, session_name: null, started_at: null, rows_buffered: 0 });
    } catch (err) {
      setSessionMsg(err.message || "Failed to stop session.");
    } finally {
      setSessionBusy(false);
      fetchSessionStatus();
    }
  }

  const summary = useMemo(() => {
    const keys = Object.keys(modules || {});
    return { count: keys.length, keys: keys.sort() };
  }, [modules]);

  const lastUpdateSecs = lastMsgAt ? Math.round((Date.now() - lastMsgAt) / 1000) : null;

  return (
    <>
      <style>{`
        @import url('https://fonts.googleapis.com/css2?family=DM+Mono:wght@400;500;600&family=Syne:wght@600;700;800&display=swap');
        * { box-sizing: border-box; }
        body { margin: 0; background: #090c10; min-height: 100vh; }
        #root { max-width: 1440px; margin: 0 auto; padding: 28px 28px 60px; text-align: left; }
        @keyframes pulse {
          0%, 100% { opacity: 1; box-shadow: 0 0 6px #00e5a0aa; }
          50% { opacity: 0.5; box-shadow: 0 0 10px #00e5a0; }
        }
        @keyframes blink {
          0%, 100% { opacity: 1; }
          50% { opacity: 0.3; }
        }
        input::placeholder { color: #2a3545; }
        input:focus { outline: none; border-color: #00e5a044 !important; box-shadow: 0 0 0 3px #00e5a010; }
        input:disabled { opacity: 0.4; cursor: not-allowed; }
        button:disabled { opacity: 0.4; cursor: not-allowed; }
        button:not(:disabled):hover { filter: brightness(1.15); transform: translateY(-1px); }
        button { transition: all 0.15s ease; }
      `}</style>

      <div style={{ fontFamily: "'DM Mono', 'Courier New', monospace" }}>

        {/* ── Header ── */}
        <div style={{
          display: "flex", justifyContent: "space-between", alignItems: "flex-start",
          marginBottom: 24, paddingBottom: 24, borderBottom: "1px solid #1a2030",
        }}>
          <div>
            <div style={{
              fontSize: 10, letterSpacing: "0.2em", textTransform: "uppercase",
              color: "#00e5a0", fontFamily: "'DM Mono', monospace", fontWeight: 600, marginBottom: 6,
            }}>
              ◈ Biometric Intelligence Platform
            </div>
            <h1 style={{
              margin: 0, fontSize: 28, fontFamily: "'Syne', sans-serif", fontWeight: 800,
              color: "#e8f0f8", letterSpacing: "-0.02em", lineHeight: 1.1,
            }}>
              Human Monitoring<br />
              <span style={{ color: "#00e5a0" }}>Interface</span>
            </h1>
            <div style={{ display: "flex", gap: 20, marginTop: 14, flexWrap: "wrap" }}>
              {[
                { label: "Connection", value: connected ? "Online" : "Offline", ok: connected },
                { label: "Modules", value: summary.count, ok: summary.count > 0 },
                { label: "Last Update", value: lastUpdateSecs !== null ? `${lastUpdateSecs}s ago` : "—", ok: lastUpdateSecs !== null && lastUpdateSecs < 5 },
              ].map(({ label, value, ok }) => (
                <div key={label} style={{ display: "flex", flexDirection: "column", gap: 2 }}>
                  <div style={{ fontSize: 9, color: "#3a4a5a", letterSpacing: "0.14em", textTransform: "uppercase" }}>{label}</div>
                  <div style={{ fontSize: 12, color: ok ? "#c8d8e8" : "#ff6666", fontWeight: 500 }}>{value}</div>
                </div>
              ))}
            </div>
          </div>
          <button
            onClick={() => window.location.reload()}
            style={{
              borderRadius: 8, padding: "9px 16px", border: "1px solid #1e2c3a",
              background: "#0f1318", color: "#ffffff", cursor: "pointer",
              fontSize: 11, fontFamily: "'DM Mono', monospace", letterSpacing: "0.08em", textTransform: "uppercase",
            }}
          >
            ↺ Reload
          </button>
        </div>

        {/* ── Camera Feed ── */}
        <div style={{
          background: "linear-gradient(145deg, #141820, #0f1318)",
          border: "1px solid #1e2530", borderTop: "2px solid #4fc3f722",
          borderRadius: 12, padding: "20px 24px",
          position: "relative", overflow: "hidden", marginBottom: 20,
        }}>
          <div style={{
            display: "flex", justifyContent: "space-between", alignItems: "center",
            marginBottom: 14, paddingBottom: 12, borderBottom: "1px solid #1e2530",
          }}>
            <h3 style={{
              margin: 0, fontSize: 11, fontFamily: "'DM Mono', monospace",
              fontWeight: 600, letterSpacing: "0.12em", textTransform: "uppercase", color: "#ffffff",
            }}>
              Camera Feed
            </h3>
            <StatusDot live={connected} />
          </div>
          <div style={{ position: "relative", display: "inline-block", width: "100%", maxWidth: 680 }}>
            {[
              { top: 0, left: 0, borderTop: "2px solid #4fc3f7", borderLeft: "2px solid #4fc3f7" },
              { top: 0, right: 0, borderTop: "2px solid #4fc3f7", borderRight: "2px solid #4fc3f7" },
              { bottom: 0, left: 0, borderBottom: "2px solid #4fc3f7", borderLeft: "2px solid #4fc3f7" },
              { bottom: 0, right: 0, borderBottom: "2px solid #4fc3f7", borderRight: "2px solid #4fc3f7" },
            ].map((s, i) => (
              <div key={i} style={{ position: "absolute", width: 16, height: 16, ...s, zIndex: 2 }} />
            ))}
            <img
              src={`${CAMERA_JPEG_URL}?t=${lastMsgAt || 0}`}
              alt="camera"
              style={{
                width: "100%", borderRadius: 6, background: "#090c10",
                display: "block", filter: "brightness(0.95) contrast(1.05)",
              }}
            />
          </div>
        </div>

        {/* ── Module Grid ── */}
        <div style={{
          display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(280px, 1fr))",
          gap: 14, marginBottom: 20,
        }}>
          <Card title="Gaze" stale={(ageSeconds(modules.gaze?.ts) ?? 999) > 3} accent="#4fc3f7">
            <KV k="state" v={modules.gaze?.state} />
            {/* <KV k="gaze" v={modules.gaze?.gaze} />
            <KV k="ear" v={modules.gaze?.ear} />
            <KV k="blinks_total" v={modules.gaze?.blinks_total} />
            <KV k="face_count" v={modules.gaze?.face_count} />
            <KV k="fps" v={modules.gaze?.fps} />
            <KV k="age_s" v={(ageSeconds(modules.gaze?.ts) ?? null)?.toFixed?.(2)} /> */}
          </Card>

          <Card title="Posture" stale={(ageSeconds(modules.posture?.ts) ?? 999) > 3} accent="#ce93d8">
            <KV k="posture" v={modules.posture?.posture} />
            {/* <KV k="movement_status" v={modules.posture?.movement_status} /> */}
            {/* <KV k="bad_posture_streak" v={modules.posture?.bad_posture_streak} /> */}
            {/* <KV k="depth_change" v={modules.posture?.depth_change} /> */}
            {/* <KV k="has_pose" v={modules.posture?.has_pose} /> */}
            {/* <KV k="fps" v={modules.posture?.fps} /> */}
            {/* <KV k="age_s" v={(ageSeconds(modules.posture?.ts) ?? null)?.toFixed?.(2)} /> */}
          </Card>

          <Card title="Emotion" stale={(ageSeconds(modules.emotion?.ts) ?? 999) > 3} accent="#ffb74d">
            <KV k="emotion" v={modules.emotion?.emotion} />
            {/* <KV k="face_count" v={modules.emotion?.face_count} /> */}
            {/* <KV k="hz" v={modules.emotion?.hz} /> */}
            {/* <KV k="age_s" v={(ageSeconds(modules.emotion?.ts) ?? null)?.toFixed?.(2)} /> */}
          </Card>

          <Card title="Stress" stale={(ageSeconds(modules.stress?.ts) ?? 999) > 3} accent="#ef9a9a">
            <KV k="dominant_stress" v={modules.stress?.dominant_stress} />
            <KV k="high_stress_ratio" v={modules.stress?.high_stress_ratio} />
            {/* <KV k="window_s" v={modules.stress?.window_s} /> */}
            {/* <KV k="n_frames" v={modules.stress?.n_frames} /> */}
            {/* <KV k="age_s" v={(ageSeconds(modules.stress?.ts) ?? null)?.toFixed?.(2)} /> */}
          </Card>

          <Card title="Mouse" stale={(ageSeconds(modules.mouse?.ts) ?? 999) > 3} accent="#80cbc4">
            <KV k="Speed" v={modules.mouse?.x} />
            {/* <KV k="y" v={modules.mouse?.y} /> */}
            {/* <KV k="speed_px_s" v={modules.mouse?.speed_px_s} /> */}
            {/* <KV k="speed_ewma_px_s" v={modules.mouse?.speed_ewma_px_s} /> */}
            {/* <KV k="idle" v={modules.mouse?.idle} /> */}
            {/* <KV k="idle_s" v={modules.mouse?.idle_s} /> */}
            {/* <KV k="age_s" v={(ageSeconds(modules.mouse?.ts) ?? null)?.toFixed?.(2)} /> */}
          </Card>

          <Card title="Heart Rate" stale={(ageSeconds(modules.hr?.ts) ?? 999) > 3} accent="#f48fb1">
            <KV k="Heart Rate" v={modules.hr?.hr_bpm} />
            {/* <KV k="age_s" v={(ageSeconds(modules.hr?.ts) ?? null)?.toFixed?.(2)} /> */}
          </Card>

          <Card title="EEG" stale={(ageSeconds(modules.eeg?.ts) ?? 999) > 3} accent="#a5d6a7">
            <KV k="state" v={modules.eeg?.state} />
            {/* <KV k="stream_name" v={modules.eeg?.stream_name} /> */}
            {/* <KV k="fs_used_hz" v={modules.eeg?.fs_used_hz} /> */}
            {/* <KV k="n_samples" v={modules.eeg?.n_samples} /> */}
            {/* <KV k="sig_std" v={modules.eeg?.sig_std} /> */}
            {/* <KV k="theta" v={modules.eeg?.theta} /> */}
            {/* <KV k="alpha" v={modules.eeg?.alpha} /> */}
            {/* <KV k="beta" v={modules.eeg?.beta} /> */}
            {/* <KV k="beta/alpha" v={modules.eeg?.beta_alpha_ratio} /> */}
            {/* <KV k="theta/beta" v={modules.eeg?.theta_beta_ratio} /> */}
            {/* <KV k="bins_published" v={modules.eeg?.bins_published} /> */}
            {/* <KV k="age_s" v={(ageSeconds(modules.eeg?.ts) ?? null)?.toFixed?.(2)} /> */}
          </Card>

          <Card title="Voice" stale={(ageSeconds(modules.voice?.ts) ?? 999) > 6} accent="#ffe082">
            <KV k="Pitch" v={modules.voice?.state} />
            {/* <KV k="mean_pitch_hz" v={modules.voice?.mean_pitch_hz} /> */}
            {/* <KV k="pitch_std_hz" v={modules.voice?.pitch_std_hz} /> */}
            {/* <KV k="mean_intensity_db" v={modules.voice?.mean_intensity_db} /> */}
            {/* <KV k="voice_activity_ratio" v={modules.voice?.voice_activity_ratio} /> */}
            {/* <KV k="voice_pause_ratio" v={modules.voice?.voice_pause_ratio} /> */}
            {/* <KV k="speech_rate_wpm" v={modules.voice?.speech_rate_wpm} /> */}
            {/* <KV k="jitter_local" v={modules.voice?.jitter_local} /> */}
            {/* <KV k="shimmer_local" v={modules.voice?.shimmer_local} /> */}
            {/* <KV k="hz" v={modules.voice?.hz} /> */}
            {/* <KV k="age_s" v={(ageSeconds(modules.voice?.ts) ?? null)?.toFixed?.(2)} /> */}
          </Card>
        </div>

        {/* ── Session Recorder ── */}
        <div style={{ marginBottom: 24 }}>
          <div style={{
            background: "linear-gradient(145deg, #141820, #0f1318)",
            border: "1px solid #1e2530",
            borderTop: `2px solid ${sessionStatus.active ? "#ff444466" : "#00e5a033"}`,
            borderRadius: 12, padding: "20px 24px",
            position: "relative", overflow: "hidden",
          }}>
            {sessionStatus.active && (
              <div style={{
                position: "absolute", top: 0, left: 0, right: 0, bottom: 0,
                background: "radial-gradient(ellipse at top left, #ff000008, transparent 60%)",
                pointerEvents: "none", animation: "blink 2s infinite",
              }} />
            )}

            <div style={{
              display: "flex", justifyContent: "space-between", alignItems: "center",
              marginBottom: 16, paddingBottom: 14, borderBottom: "1px solid #1e2530",
            }}>
              <h3 style={{
                margin: 0, fontSize: 11, fontFamily: "'DM Mono', monospace",
                fontWeight: 600, letterSpacing: "0.12em", textTransform: "uppercase", color: "#ffffff",
              }}>
                Session Recorder
              </h3>
              {sessionStatus.active && (
                <div style={{
                  display: "flex", alignItems: "center", gap: 6,
                  fontSize: 10, color: "#ff6666", letterSpacing: "0.1em",
                  fontWeight: 600, textTransform: "uppercase",
                }}>
                  <span style={{
                    width: 6, height: 6, borderRadius: "50%",
                    background: "#ff4444", boxShadow: "0 0 6px #ff4444",
                    animation: "pulse 1s infinite",
                  }} />
                  Recording
                </div>
              )}
            </div>

            <div style={{ display: "flex", gap: 10, marginBottom: 16, flexWrap: "wrap" }}>
              <input
                type="text"
                placeholder="session_name.csv"
                value={sessionName}
                onChange={(e) => setSessionName(e.target.value)}
                disabled={sessionStatus.active || sessionBusy}
                style={{
                  flex: "1 1 260px", minWidth: 200, borderRadius: 8,
                  border: "1px solid #1e2c3a", background: "#090c10", color: "#c8d8e8",
                  padding: "10px 14px", fontSize: 12,
                  fontFamily: "'DM Mono', monospace", letterSpacing: "0.04em",
                }}
              />
              {!sessionStatus.active ? (
                <button
                  onClick={handleStartSession} disabled={sessionBusy}
                  style={{
                    borderRadius: 8, padding: "10px 18px", border: "1px solid #00e5a033",
                    background: "linear-gradient(135deg, #00c87820, #00e5a010)", color: "#00e5a0",
                    cursor: "pointer", fontSize: 11, fontFamily: "'DM Mono', monospace",
                    fontWeight: 600, letterSpacing: "0.1em", textTransform: "uppercase",
                  }}
                >
                  ▶ Start
                </button>
              ) : (
                <button
                  onClick={handleStopSession} disabled={sessionBusy}
                  style={{
                    borderRadius: 8, padding: "10px 18px", border: "1px solid #ff444433",
                    background: "linear-gradient(135deg, #ff000020, #ff444410)", color: "#ff6666",
                    cursor: "pointer", fontSize: 11, fontFamily: "'DM Mono', monospace",
                    fontWeight: 600, letterSpacing: "0.1em", textTransform: "uppercase",
                  }}
                >
                  ■ Stop
                </button>
              )}
            </div>

            <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(160px, 1fr))", gap: 12 }}>
              {[
                { label: "Status", value: sessionStatus.active ? "Recording" : "Idle", highlight: sessionStatus.active },
                { label: "Session", value: sessionStatus.session_name },
                { label: "Started At", value: sessionStatus.started_at },
                { label: "Rows Buffered", value: sessionStatus.rows_buffered },
              ].map(({ label, value, highlight }) => (
                <div key={label} style={{
                  background: "#090c10", borderRadius: 8,
                  padding: "10px 12px", border: "1px solid #141820",
                }}>
                  <div style={{ fontSize: 9, color: "#3a4a5a", letterSpacing: "0.14em", textTransform: "uppercase", marginBottom: 4 }}>{label}</div>
                  <div style={{ fontSize: 12, color: highlight ? "#ff6666" : value ? "#c8d8e8" : "#2a3545", fontWeight: 500 }}>{fmt(value)}</div>
                </div>
              ))}
            </div>

            {sessionMsg && (
              <div style={{
                marginTop: 12, padding: "8px 12px", borderRadius: 6,
                background: "#090c10", border: "1px solid #1e2530",
                color: "#8899aa", fontSize: 11, letterSpacing: "0.04em",
              }}>
                {sessionMsg}
              </div>
            )}
          </div>
        </div>

        {/* ── Footer ── */}
        <div style={{
          marginTop: 16, paddingTop: 20, borderTop: "1px solid #141820",
          display: "flex", justifyContent: "space-between", alignItems: "center",
          flexWrap: "wrap", gap: 8,
        }}>
          <div style={{ fontSize: 10, color: "#2a3545", letterSpacing: "0.1em", textTransform: "uppercase" }}>
            Human Monitoring System
          </div>
          <div style={{ fontSize: 10, color: "#2a3545", letterSpacing: "0.08em" }}>
            Polling 500ms · Session check 2s
          </div>
        </div>

      </div>
    </>
  );
}

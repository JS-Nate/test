// ws.js
export function connectHmsWS(onMessage) {
  const ws = new WebSocket("ws://localhost:8000/ws");

  ws.onopen = () => console.log("WS connected");
  ws.onclose = () => console.log("WS closed");
  ws.onerror = (e) => console.error("WS error", e);

  ws.onmessage = (evt) => {
    const msg = JSON.parse(evt.data);
    onMessage(msg);
  };

  return ws;
}

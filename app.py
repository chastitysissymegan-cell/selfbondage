"""
Batch Scheduler — Private Server
Deploy to Render (free tier) at render.com
pip install flask gunicorn
Start: gunicorn app:app
"""

from flask import Flask, request, jsonify, render_template_string
from datetime import datetime
import json, os, uuid, threading

app = Flask(__name__)
_lock = threading.Lock()

# ── Simple file-based storage (Render persists /tmp between restarts on free tier)
DATA_FILE = os.path.join(os.environ.get("DATA_DIR", "/tmp"), "data.json")

def _load():
    if not os.path.exists(DATA_FILE):
        return {"sessions": [], "votes": {}, "punishments": [
            "Add 15 minutes to next session",
            "Next penalty wheel spins twice",
            "Halfway penalty fires automatically next session",
            "Sentence extension doubles next loop",
            "Next session time multiplied by 1.5",
        ]}
    with open(DATA_FILE) as f:
        return json.load(f)

def _save(data):
    with open(DATA_FILE, "w") as f:
        json.dump(data, f, indent=2)

def _fmt(mins):
    h, m = divmod(int(mins), 60)
    if h and m: return f"{h}h {m}m"
    if h:       return f"{h}h"
    return f"{m}m"

# ══════════════════════════════════════════════════════════════════════════════
#  API ROUTES
# ══════════════════════════════════════════════════════════════════════════════

@app.route("/api/session", methods=["POST"])
def post_session():
    """Client posts session result here."""
    body = request.json or {}
    with _lock:
        data = _load()
        session = {
            "id":           str(uuid.uuid4())[:8],
            "ts":           datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC"),
            "user_id":      body.get("user_id", "unknown"),
            "mistress":     body.get("mistress", "—"),
            "session_min":  round(body.get("session_min", 0), 1),
            "penalties":    body.get("penalties", 0),
            "stay_ins":     body.get("stay_ins", 0),
            "ended":        body.get("ended", True),
            "vote_add":     0,
            "vote_let_go":  0,
            "vote_closed":  False,
        }
        data["sessions"].insert(0, session)
        data["sessions"] = data["sessions"][:50]   # keep last 50
        _save(data)
    return jsonify({"ok": True, "session_id": session["id"]})


@app.route("/api/vote", methods=["POST"])
def post_vote():
    """Vote on an active session — add_time or let_go."""
    body      = request.json or {}
    sess_id   = body.get("session_id")
    vote_type = body.get("vote")   # "add_time" or "let_go"
    voter_id  = body.get("voter_id", "anon")

    if vote_type not in ("add_time", "let_go"):
        return jsonify({"ok": False, "error": "invalid vote"}), 400

    with _lock:
        data = _load()
        # Prevent double voting
        vote_key = f"{sess_id}:{voter_id}"
        if vote_key in data.get("votes", {}):
            return jsonify({"ok": False, "error": "already voted"}), 400

        for s in data["sessions"]:
            if s["id"] == sess_id:
                if s["vote_closed"]:
                    return jsonify({"ok": False, "error": "voting closed"}), 400
                if vote_type == "add_time":
                    s["vote_add"] += 1
                else:
                    s["vote_let_go"] += 1
                data.setdefault("votes", {})[vote_key] = vote_type
                break
        _save(data)
    return jsonify({"ok": True})


@app.route("/api/votes/<session_id>", methods=["GET"])
def get_votes(session_id):
    """Client polls this to get current vote tally."""
    with _lock:
        data = _load()
    for s in data["sessions"]:
        if s["id"] == session_id:
            return jsonify({
                "add_time":  s["vote_add"],
                "let_go":    s["vote_let_go"],
                "closed":    s["vote_closed"],
            })
    return jsonify({"error": "not found"}), 404


@app.route("/api/votes/<session_id>/close", methods=["POST"])
def close_votes(session_id):
    """Client calls this when voting period ends."""
    with _lock:
        data = _load()
        for s in data["sessions"]:
            if s["id"] == session_id:
                s["vote_closed"] = True
                break
        _save(data)
    return jsonify({"ok": True})


@app.route("/api/leaderboard", methods=["GET"])
def get_leaderboard():
    with _lock:
        data = _load()
    top = sorted(data["sessions"], key=lambda x: x["session_min"], reverse=True)[:10]
    return jsonify(top)


@app.route("/api/punishments", methods=["GET"])
def get_punishments():
    with _lock:
        data = _load()
    return jsonify(data.get("punishments", []))


@app.route("/api/punishments", methods=["POST"])
def add_punishment():
    body = request.json or {}
    text = body.get("text", "").strip()
    if not text or len(text) > 200:
        return jsonify({"ok": False, "error": "invalid"}), 400
    with _lock:
        data = _load()
        data.setdefault("punishments", []).append(text)
        _save(data)
    return jsonify({"ok": True})


# ══════════════════════════════════════════════════════════════════════════════
#  WEB DASHBOARD
# ══════════════════════════════════════════════════════════════════════════════

DASHBOARD = """
<!DOCTYPE html>
<html>
<head>
<title>Batch Scheduler — Dashboard</title>
<meta charset="utf-8">
<meta http-equiv="refresh" content="30">
<style>
  * { box-sizing: border-box; margin: 0; padding: 0; }
  body { background: #0f1117; color: #e8eaf0; font-family: 'Segoe UI', sans-serif;
         padding: 24px; }
  h1 { color: #4f8ef7; font-size: 22px; margin-bottom: 4px; }
  .sub { color: #6b7280; font-size: 12px; margin-bottom: 28px; }
  h2 { color: #6b7280; font-size: 11px; font-weight: 700; letter-spacing: 1px;
       text-transform: uppercase; margin-bottom: 12px; margin-top: 28px; }
  table { width: 100%; border-collapse: collapse; font-size: 13px; }
  th { color: #6b7280; font-weight: 600; text-align: left; padding: 6px 10px;
       border-bottom: 1px solid #2a2d3a; }
  td { padding: 8px 10px; border-bottom: 1px solid #1a1d27; }
  tr:hover td { background: #1a1d27; }
  .badge { display: inline-block; padding: 2px 8px; border-radius: 4px;
           font-size: 11px; font-weight: 600; }
  .green  { background: #052e16; color: #3ecf8e; }
  .red    { background: #2d0a0a; color: #f75f5f; }
  .yellow { background: #2d2200; color: #f5c542; }
  .blue   { background: #0a1628; color: #4f8ef7; }
  .vote-row { display: flex; gap: 12px; align-items: center; }
  .vote-btn { padding: 4px 14px; border-radius: 6px; border: none; cursor: pointer;
              font-size: 12px; font-weight: 600; }
  .btn-add { background: #f75f5f; color: white; }
  .btn-let { background: #3ecf8e; color: #0a0a0a; }
  .pun-list { list-style: none; }
  .pun-list li { padding: 8px 12px; background: #1a1d27; border-radius: 6px;
                 margin-bottom: 6px; font-size: 13px; color: #e8eaf0; }
  .add-form { display: flex; gap: 8px; margin-top: 12px; }
  .add-form input { flex: 1; background: #1a1d27; border: 1px solid #2a2d3a;
                    color: #e8eaf0; padding: 8px 12px; border-radius: 6px;
                    font-size: 13px; }
  .add-form button { background: #4f8ef7; color: white; border: none; padding: 8px 16px;
                     border-radius: 6px; cursor: pointer; font-weight: 600; }
</style>
</head>
<body>
<h1>⚡ Batch Scheduler</h1>
<p class="sub">Private dashboard — refreshes every 30 seconds</p>

<h2>Recent Sessions</h2>
<table>
  <tr>
    <th>ID</th><th>Time</th><th>Mistress</th><th>Session</th>
    <th>Penalties</th><th>Stay-ins</th><th>Status</th><th>Votes</th>
  </tr>
  {% for s in sessions %}
  <tr>
    <td><code>{{ s.id }}</code></td>
    <td style="color:#6b7280">{{ s.ts }}</td>
    <td style="color:{{ mistress_colour(s.mistress) }}">{{ s.mistress }}</td>
    <td><strong>{{ fmt(s.session_min) }}</strong></td>
    <td>{{ s.penalties }}</td>
    <td>{{ s.stay_ins }}</td>
    <td>
      {% if s.ended %}
        <span class="badge red">ENDED</span>
      {% else %}
        <span class="badge green">ACTIVE</span>
      {% endif %}
    </td>
    <td>
      {% if not s.vote_closed %}
      <div class="vote-row">
        <form method="post" action="/vote/{{ s.id }}/add_time" style="display:inline">
          <button class="vote-btn btn-add">+Time ({{ s.vote_add }})</button>
        </form>
        <form method="post" action="/vote/{{ s.id }}/let_go" style="display:inline">
          <button class="vote-btn btn-let">Let go ({{ s.vote_let_go }})</button>
        </form>
      </div>
      {% else %}
        <span style="color:#6b7280">+{{ s.vote_add }} / free {{ s.vote_let_go }}</span>
      {% endif %}
    </td>
  </tr>
  {% endfor %}
</table>

<h2>Leaderboard — Longest Sessions</h2>
<table>
  <tr><th>Rank</th><th>ID</th><th>Mistress</th><th>Session</th><th>Stay-ins</th></tr>
  {% for i, s in enumerate(leaderboard) %}
  <tr>
    <td style="color:#f5c542">{{ i+1 }}</td>
    <td><code>{{ s.id }}</code></td>
    <td style="color:{{ mistress_colour(s.mistress) }}">{{ s.mistress }}</td>
    <td><strong>{{ fmt(s.session_min) }}</strong></td>
    <td>{{ s.stay_ins }}</td>
  </tr>
  {% endfor %}
</table>

<h2>Punishment Pool</h2>
<ul class="pun-list">
  {% for p in punishments %}
  <li>{{ p }}</li>
  {% endfor %}
</ul>
<div class="add-form">
  <form method="post" action="/punishment/add" style="display:flex;gap:8px;width:100%">
    <input name="text" placeholder="Add a punishment to the pool..." maxlength="200">
    <button type="submit">Add</button>
  </form>
</div>

</body>
</html>
"""

MISTRESS_COLOURS = {
    "Lady Vesper":      "#a0c4ff",
    "Mistress Raven":   "#c084fc",
    "Countess Isolde":  "#f9a8d4",
    "Mistress Scarlett":"#f87171",
    "Lady Thorne":      "#4ade80",
    "Mistress Nyx":     "#818cf8",
}

@app.route("/")
def dashboard():
    with _lock:
        data = _load()
    top = sorted(data["sessions"], key=lambda x: x["session_min"], reverse=True)[:10]
    return render_template_string(
        DASHBOARD,
        sessions=data["sessions"][:20],
        leaderboard=top,
        punishments=data.get("punishments", []),
        fmt=_fmt,
        enumerate=enumerate,
        mistress_colour=lambda m: MISTRESS_COLOURS.get(m, "#6b7280"),
    )


@app.route("/vote/<session_id>/<vote_type>", methods=["POST"])
def web_vote(session_id, vote_type):
    """Simple form-based vote from dashboard."""
    voter_id = request.remote_addr
    if vote_type not in ("add_time", "let_go"):
        return "invalid", 400
    with _lock:
        data = _load()
        vote_key = f"{session_id}:{voter_id}"
        if vote_key not in data.get("votes", {}):
            for s in data["sessions"]:
                if s["id"] == session_id and not s["vote_closed"]:
                    if vote_type == "add_time":
                        s["vote_add"] += 1
                    else:
                        s["vote_let_go"] += 1
                    data.setdefault("votes", {})[vote_key] = vote_type
                    break
        _save(data)
    from flask import redirect
    return redirect("/")


@app.route("/punishment/add", methods=["POST"])
def web_add_punishment():
    text = request.form.get("text", "").strip()
    if text and len(text) <= 200:
        with _lock:
            data = _load()
            data.setdefault("punishments", []).append(text)
            _save(data)
    from flask import redirect
    return redirect("/")


if __name__ == "__main__":
    app.run(debug=True)

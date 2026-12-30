#!/usr/bin/env python3
"""DASH multiplayer. Avvio: python3 dash.py"""
import json, os, random, secrets, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

LOCK = threading.Lock()
P = []  # giocatori, il primo e' l'host
G = {"phase": "lobby", "log": []}


def name(c):
    r, s = c
    return "Jolly" if r == 0 else {1: "A", 11: "J", 12: "Q", 13: "K"}.get(r, str(r)) + s


def value(c):
    r, s = c
    if r == 0:
        return -1
    return 0 if r == 13 and s in "♥♦" else r


def log(t):
    G["log"] = (G["log"] + [t])[-8:]


def draw():
    if not G["deck"]:
        G["deck"], G["pile"] = G["pile"][:-1], G["pile"][-1:]
        random.shuffle(G["deck"])
    return G["deck"].pop() if G["deck"] else None


def give(p):
    c = draw()
    if c:
        p["cards"].append([secrets.token_hex(4), c])


def tell(p, t):
    p["msg"] = [secrets.token_hex(3), t]


def start(jolly):
    deck = [(r, s) for r in range(1, 14) for s in "♠♥♦♣"] * 2 + [(0, "")] * jolly
    random.shuffle(deck)
    G.update(phase="peek", deck=deck, pile=[], turn=random.randrange(len(P)), drawn=None,
             window=False, n=0, queue=[], dash=None, winners=[], log=[])
    for p in P:
        p.update(cards=[], seen=[], msg=None)
        for _ in range(4):
            give(p)


def discard(p, c):
    G["pile"].append(c)
    if c[0] in (11, 12):
        G["queue"].append([P.index(p), "J" if c[0] == 11 else "Q"])
    log("%s scarta %s" % (p["name"], name(c)))


def penalty(p, c, why):
    give(p)
    log("PENALITÀ %s: %s (%s)" % (p["name"], why, name(c)))


def finish():
    scores = [sum(value(c) for _, c in p["cards"]) for p in P]
    G["phase"] = "end"
    G["winners"] = [i for i, s in enumerate(scores) if s == min(scores)]


def find(uid):
    for p in P:
        for i, (u, c) in enumerate(p["cards"]):
            if u == uid:
                return p, i, c
    raise ValueError("Carta non più disponibile")


def act(p, d):
    a, me, ph = d.get("a"), P.index(p), G["phase"]
    if a == "reset" and me == 0 and ph in ("lobby", "end"):
        P.clear()
        G.clear()
        G.update(phase="lobby", log=[])
    elif a == "bot" and me == 0 and ph == "lobby" and len(P) < 12:
        P.append({"tok": secrets.token_hex(8), "bot": True, "cards": [],
                  "name": "Bot %d" % (1 + sum(1 for q in P if q.get("bot")))})
    elif a == "start" and me == 0 and ph in ("lobby", "end") and len(P) > 1:
        start(max(0, min(4, int(d.get("jolly", 4)))))
    elif a == "peek" and ph == "peek":
        o, i, c = find(d["c"])
        if o is p and d["c"] not in p["seen"] and len(p["seen"]) < 2:
            p["seen"].append(d["c"])
            shown = ["carta %d: %s" % (n + 1, name(x)) for n, (u, x) in enumerate(p["cards"]) if u in p["seen"]]
            tell(p, "Memorizza! " + ", ".join(shown))
            if all(len(q["seen"]) == 2 for q in P):
                G["phase"] = "play"
    elif a == "draw" and ph == "play" and me == G["turn"] and not G["drawn"] and not G["queue"]:
        if G["dash"] == me:
            return finish()
        G["window"] = False
        G["drawn"] = draw()
    elif a == "dash" and ph == "play" and me == G["turn"] and G["drawn"] and G["dash"] is None:
        G["dash"] = me
        log("%s: DASH! Ultimo giro" % p["name"])
    elif a in ("throw", "replace") and me == G["turn"] and G["drawn"]:
        out = G["drawn"]
        if a == "replace":
            o, i, c = find(d["c"])
            if o is not p:
                return
            p["cards"][i] = [secrets.token_hex(4), out]
            out = c
        G.update(drawn=None, window=True, n=G["n"] + 1, turn=(me + 1) % len(P))
        discard(p, out)
    elif a == "attack" and ph == "play" and G["pile"] and not (me == G["turn"] and G["drawn"]):
        o, i, c = find(d["c"])
        if o is not p:
            return
        if not G["window"] or d.get("n") != G["n"]:
            penalty(p, c, "troppo tardi")
        elif value(c) != value(G["pile"][-1]):
            penalty(p, c, "carta sbagliata")
        else:
            p["cards"].pop(i)
            discard(p, c)
            if not p["cards"]:
                give(p)
    elif a in ("see", "swap", "skip") and G["queue"] and G["queue"][0][0] == me:
        kind = G["queue"][0][1]
        if a == "see" and kind == "Q":
            o, i, c = find(d["c"])
            tell(p, "Carta %d di %s: %s" % (i + 1, o["name"], name(c)))
        elif a == "swap" and kind == "J":
            o, i, _ = find(d["c"])
            q, j, _ = find(d["c2"])
            if o is q:
                raise ValueError("Scegli due giocatori diversi")
            o["cards"][i], q["cards"][j] = q["cards"][j], o["cards"][i]
            log("%s scambia: %s #%d ↔ %s #%d" % (p["name"], o["name"], i + 1, q["name"], j + 1))
        elif a != "skip":
            return
        G["queue"].pop(0)
    elif a == "marceca" and me == 0 and ph == "end":
        while len(G["winners"]) > 1:
            cards = {i: draw() for i in G["winners"]}
            if None in cards.values():
                break
            G["pile"] += cards.values()
            log("Marceca: " + ", ".join("%s %s" % (P[i]["name"], name(c)) for i, c in cards.items()))
            low = min(value(c) for c in cards.values())
            G["winners"] = [i for i, c in cards.items() if value(c) == low]


def bot_tick():
    """Al massimo una mossa di un bot, con pause da umano."""
    ph = G["phase"]
    wait = time.time() - G.get("t", 0)
    for me, p in enumerate(P):
        if not p.get("bot") or ph not in ("peek", "play"):
            continue
        d = None
        known = [(value(c), u, c) for u, c in p["cards"] if u in p["seen"]]
        unknown = [u for u, _ in p["cards"] if u not in p["seen"]]
        high = max(known) if known else None
        if ph == "peek":
            if len(p["seen"]) < 2:
                d = {"a": "peek", "c": unknown[0]}
        elif G["queue"]:
            if G["queue"][0][0] == me and wait > 2:
                others = [u for q in P if q is not p for u, _ in q["cards"]]
                if G["queue"][0][1] == "Q" and unknown:
                    p["seen"].append(unknown[0])
                    d = {"a": "skip"}
                elif G["queue"][0][1] == "J" and high and high[0] >= 8:
                    d = {"a": "swap", "c": high[1], "c2": random.choice(others)}
                else:
                    d = {"a": "skip"}
        else:
            match = [k for k in known if G["window"] and value(k[2]) == value(G["pile"][-1])]
            if match and wait > 1.5 and p.get("tried") != G["n"]:
                if random.random() < 0.6:
                    d = {"a": "attack", "c": match[0][1], "n": G["n"]}
                else:
                    p["tried"] = G["n"]
            elif me == G["turn"] and not G["drawn"] and wait > 4:
                d = {"a": "draw"}
            elif me == G["turn"] and G["drawn"] and wait > 1.5:
                v = value(G["drawn"])
                if G["dash"] is None and sum(k[0] for k in known) + 6 * len(unknown) <= 8:
                    act(p, {"a": "dash"})
                target = high[1] if high and high[0] > v else None
                if not target and unknown and v <= 4:
                    target = unknown[0]
                if target:
                    i = find(target)[1]
                    d = {"a": "replace", "c": target}
                    act(p, d)
                    p["seen"].append(p["cards"][i][0])
                    G["t"] = time.time()
                    return
                d = {"a": "throw"}
        if d:
            act(p, d)
            G["t"] = time.time()
            return


def view(p):
    me, ph = P.index(p), G["phase"]
    end = ph == "end"
    v = {"phase": ph, "me": me, "log": G["log"], "msg": p.get("msg"),
         "players": [{"name": q["name"],
                      "cards": [[u, name(c) if end else ""] for u, c in q.get("cards", [])],
                      "score": sum(value(c) for _, c in q["cards"]) if end else None} for q in P]}
    if ph != "lobby":
        v.update(turn=G["turn"], n=G["n"], dash=G["dash"], winners=G["winners"],
                 top=name(G["pile"][-1]) if G["pile"] else "-",
                 drawn=name(G["drawn"]) if G["drawn"] and G["turn"] == me else None,
                 ability=G["queue"][0] if G["queue"] else None)
    return v


PAGE = r"""<!DOCTYPE html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>DASH</title><style>
body{margin:0;padding:12px;background:#10231c;color:#fff;font:16px system-ui,sans-serif}
button,input,select{font:inherit;padding:10px 14px;border-radius:8px;border:0;margin:3px}
button{background:#ffd23f;color:#111;font-weight:700}
.card{width:58px;height:82px;background:#b3263e;color:#fff;border:3px solid #fff;padding:0}
.face{background:#fff;color:#111}.sel{outline:4px solid #3df}
.pl{border:2px solid #355;border-radius:10px;padding:8px;margin:8px 0}.turn{border-color:#ffd23f}
#msg{color:#3df;font-size:20px;font-weight:700;min-height:26px}small{opacity:.7}
</style><h2>DASH</h2><div id="msg"></div><div id="app"></div><script>
let tok=localStorage.getItem("dash")||"",S,first=null,lastMsg="",old="",timer;
const $=i=>document.getElementById(i);
function el(tag,text,parent,fn,cls){const e=document.createElement(tag);e.textContent=text||"";if(fn)e.onclick=fn;if(cls)e.className=cls;parent.appendChild(e);return e}
function flash(t){$("msg").textContent=t;clearTimeout(timer);timer=setTimeout(()=>$("msg").textContent="",6000)}
async function send(d){try{const r=await(await fetch("/api",{method:"POST",body:JSON.stringify({...d,tok})})).json();
 if(r.tok){tok=r.tok;localStorage.setItem("dash",tok)}
 if(r.error)flash(r.error);
 if(r.state){S=r.state;render()}else if(r.join){S=null;join()}}catch(e){flash("Connessione persa...")}}
function join(){if($("nm"))return;old="";const a=$("app");a.textContent="";const i=el("input","",a);i.id="nm";i.placeholder="Il tuo nome";el("button","Entra",a,()=>send({a:"join",name:i.value}))}
function tap(pi,uid){const q=S.ability,mine=pi===S.me;
 if(S.phase==="peek"){if(mine)send({a:"peek",c:uid})}
 else if(q&&q[0]===S.me){if(q[1]==="Q")send({a:"see",c:uid});else if(!first){first=uid;old="";render()}else{send({a:"swap",c:first,c2:uid});first=null}}
 else if(mine&&S.drawn)send({a:"replace",c:uid});
 else if(mine&&S.n)send({a:"attack",c:uid,n:S.n})}
function render(){
 if(S.msg&&S.msg[0]!==lastMsg){lastMsg=S.msg[0];flash(S.msg[1])}
 const key=JSON.stringify([S,first]);if(key===old)return;old=key;
 const a=$("app"),host=S.me===0;const sel=$("jo")?$("jo").value:"4";a.textContent="";
 const startBtn=()=>{el("span"," Jolly: ",a);const s=el("select","",a);s.id="jo";[4,3,2,1,0].forEach(n=>el("option",n,s));s.value=sel;el("button","Inizia partita",a,()=>send({a:"start",jolly:s.value}))};
 if(S.phase==="lobby"){el("p","In attesa: "+S.players.map(p=>p.name).join(", "),a);if(host){startBtn();el("button","Aggiungi bot",a,()=>send({a:"bot"}));el("button","Svuota tavolo",a,()=>send({a:"reset"}))}return}
 const mine=S.turn===S.me,q=S.ability;
 if(S.phase==="peek")el("p","Tocca 2 delle tue carte per guardarle.",a);
 else if(S.phase==="play"){
  el("p","Scarti: "+S.top+" · Turno di "+S.players[S.turn].name+(S.dash!==null?" · DASH!":""),a);
  if(q){el("p",q[0]===S.me?(q[1]==="Q"?"Q: tocca una carta da guardare":"J: tocca due carte di giocatori diversi"):S.players[q[0]].name+" usa "+q[1],a);if(q[0]===S.me)el("button","Salta abilità",a,()=>{first=null;send({a:"skip"})})}
  else if(mine&&!S.drawn)el("button",S.dash===S.me?"Scopri le carte":"Pesca",a,()=>send({a:"draw"}));
  if(S.drawn){el("p","Hai pescato "+S.drawn+". Scartala o tocca la carta da sostituire.",a);el("button","Scarta",a,()=>send({a:"throw"}));if(S.dash===null)el("button","DASH!",a,()=>send({a:"dash"}))}
 }else{el("h3","Vince: "+S.winners.map(i=>S.players[i].name).join(" e "),a);if(host){if(S.winners.length>1)el("button","Spareggio Marceca",a,()=>send({a:"marceca"}));startBtn();el("button","Nuovo tavolo",a,()=>send({a:"reset"}))}}
 S.players.map((p,i)=>i).sort((x,y)=>(y===S.me)-(x===S.me)).forEach(i=>{const p=S.players[i],d=el("div","",a,null,"pl"+(S.turn===i?" turn":""));
  el("div",p.name+(i===S.me?" (tu)":"")+(p.score===null?"":": "+p.score+" punti"),d);
  p.cards.forEach((c,n)=>el("button",c[1]||n+1,d,()=>tap(i,c[0]),"card"+(c[1]?" face":"")+(first===c[0]?" sel":"")))});
 S.log.slice().reverse().forEach(t=>el("div",t,el("small","",a)))}
async function poll(){await send({a:"state"});setTimeout(poll,700)}
poll();
</script>"""


class H(BaseHTTPRequestHandler):
    def reply(self, body, ctype="application/json"):
        self.send_response(200)
        self.send_header("Content-Type", ctype + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self.reply(PAGE.encode(), "text/html")

    def do_POST(self):
        out = {}
        try:
            d = json.loads(self.rfile.read(min(int(self.headers["Content-Length"]), 2000)))
            with LOCK:
                p = next((q for q in P if q["tok"] == d.get("tok")), None)
                if not p and d.get("a") == "join":
                    n = str(d.get("name", "")).strip()[:16]
                    if G["phase"] != "lobby" or len(P) >= 12 or not n:
                        raise ValueError("Non puoi entrare: partita iniziata, piena o nome vuoto")
                    p = {"tok": secrets.token_hex(8), "name": n, "cards": []}
                    P.append(p)
                    out["tok"] = p["tok"]
                if not p:
                    out["join"] = True
                else:
                    try:
                        act(p, d)
                        if d.get("a") != "state":
                            G["t"] = time.time()
                        elif p in P:
                            bot_tick()
                    except ValueError as e:
                        out["error"] = str(e)
                    if p in P:
                        out["state"] = view(p)
                    else:
                        out["join"] = True
        except Exception as e:
            out["error"] = str(e)
        self.reply(json.dumps(out).encode())

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8080"))
    print("DASH acceso sulla porta %d" % port)
    ThreadingHTTPServer(("0.0.0.0", port), H).serve_forever()

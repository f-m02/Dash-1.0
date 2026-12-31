#!/usr/bin/env python3
"""DASH multiplayer. Avvio: python3 dash.py"""
import itertools, json, os, random, secrets, threading, time
SEQ = itertools.count(1)
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

LOCK = threading.Lock()
ROOMS = {}
CHAT = []
P = []  # giocatori, il primo e' l'host
G = {"phase": "lobby", "log": []}


def name(c):
    r, s = c
    return "Jolly" if r == 0 else {1: "A", 11: "J", 12: "Q", 13: "K"}.get(r, str(r)) + s


def code(c):
    r, x = c
    if r == 0:
        return "X1"
    return {1: "A", 10: "0", 11: "J", 12: "Q", 13: "K"}.get(r, str(r)) + {"♠": "S", "♥": "H", "♦": "D", "♣": "C"}[x]


def value(c):
    r, s = c
    if r == 0:
        return -1
    return 0 if r == 13 and s in "♥♦" else r


def log(t, hi=()):
    G["log"] = (G["log"] + [t])[-12:]
    G["ev"] = (G.get("ev", []) + [[next(SEQ), t, list(hi)]])[-8:]


def draw():
    if not G["deck"]:
        G["deck"], G["pile"] = G["pile"][:-1], G["pile"][-1:]
        random.shuffle(G["deck"])
    return G["deck"].pop() if G["deck"] else None


def give(p):
    c = draw()
    if c:
        p["cards"].append([secrets.token_hex(4), c])


def tell(p, t, cards=()):
    p["msg"] = [secrets.token_hex(3), t, {u: code(c) for u, c in cards}]


def start(jolly, mode="fiore"):
    deck = [(r, s) for r in range(1, 14) for s in "♠♥♦♣"] * 2 + [(0, "")] * jolly
    random.shuffle(deck)
    G.update(phase="peek", deck=deck, pile=[], turn=random.randrange(len(P)), drawn=None,
             window=False, n=0, last=None, snapped=False, scores=[None] * len(P), votes=[], jolly=jolly, mode="trad" if mode == "trad" else "fiore", ev=[], queue=[], dash=None, winners=[], log=[])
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


def declare(p, guesses):
    """Carta indovinata: vale se stessa. Sbagliata: un punto in piu'."""
    me = P.index(p)
    pts = 0
    for u, c in p["cards"]:
        v = value(c)
        ok = str(guesses.get(u)) == str(v)
        pts += v if ok else v + 1
    G["scores"][me] = pts
    log("%s fa %d punti" % (p["name"], pts))
    G["turn"] = (me + 1) % len(P)
    if None not in G["scores"]:
        G["phase"] = "end"
        G["winners"] = [i for i, x in enumerate(G["scores"]) if x == min(G["scores"])]


def find(uid):
    for p in P:
        for i, (u, c) in enumerate(p["cards"]):
            if u == uid:
                return p, i, c
    raise ValueError("Carta non più disponibile")


def act(p, d):
    a, me, ph = d.get("a"), P.index(p), G["phase"]
    if a == "leave":
        P.remove(p)
        P.sort(key=lambda q: bool(q.get("bot")))
        if G["phase"] != "lobby":
            log("%s ha lasciato la stanza" % p["name"])
            G.clear()
            G.update(phase="lobby", log=[])
            for q in P:
                q.update(cards=[], seen=[], msg=None)
    elif (a == "abort" and me == 0) or (a == "kick" and me == 0 and 0 < int(d.get("i", 0)) < len(P)):
        if a == "kick":
            P.pop(int(d["i"]))
        G.clear()
        G.update(phase="lobby", log=[])
        for q in P:
            q.update(cards=[], seen=[], msg=None)
    elif a == "chat":
        t = str(d.get("text", "")).strip()[:200]
        if t:
            CHAT.append([p["name"], t])
            del CHAT[:-30]
    elif a == "guess" and ph == "guess" and me == G["turn"]:
        declare(p, d.get("g") or {})
    elif a == "again" and ph == "end":
        if me not in G["votes"]:
            G["votes"].append(me)
        if all(i in G["votes"] or q.get("bot") for i, q in enumerate(P)):
            start(G["jolly"], G["mode"])
    elif a == "reset" and me == 0 and ph in ("lobby", "end"):
        CHAT.clear()
        P.clear()
        G.clear()
        G.update(phase="lobby", log=[])
    elif a == "bot" and me == 0 and ph == "lobby" and len(P) < 12:
        P.append({"tok": secrets.token_hex(8), "bot": True, "cards": [],
                  "name": "Bot %d" % (1 + sum(1 for q in P if q.get("bot")))})
    elif a == "start" and me == 0 and ph == "lobby" and len(P) > 1:
        start(max(0, min(4, int(d.get("jolly", 4)))), d.get("mode"))
    elif a == "peek" and ph == "peek":
        o, i, c = find(d["c"])
        if o is p and d["c"] not in p["seen"] and len(p["seen"]) < 2:
            p["seen"].append(d["c"])
            p["cards"].sort(key=lambda x: x[0] not in p["seen"])
            tell(p, "Memorizza!", [x for x in p["cards"] if x[0] in p["seen"]])
            if all(len(q["seen"]) == 2 for q in P):
                G["phase"] = "play"
    elif a == "draw" and ph == "play" and me == G["turn"] and not G["drawn"] and not G["queue"]:
        if G["dash"] == me:
            if G["mode"] == "trad":
                G["scores"] = [sum(value(c) for _, c in q["cards"]) for q in P]
                G["winners"] = [i for i, x in enumerate(G["scores"]) if x == min(G["scores"])]
                G["phase"] = "end"
            else:
                G["phase"] = "guess"
            return
        G["window"] = False
        G["drawn"] = draw()
    elif a == "dash" and ph == "play" and me == G["last"] and G["window"] and G["dash"] is None:
        G["dash"] = me
        log("%s: DASH! Ultimo giro" % p["name"])
    elif a in ("throw", "replace") and me == G["turn"] and G["drawn"]:
        out = G["drawn"]
        if a == "replace":
            o, i, c = find(d["c"])
            if o is not p:
                return
            p["cards"][i] = [secrets.token_hex(4), out]
            log("⇄ %s scambia una sua carta con la pescata" % p["name"], [p["cards"][i][0]])
            out = c
        G.update(drawn=None, window=True, last=me, snapped=False, n=G["n"] + 1, turn=(me + 1) % len(P))
        discard(p, out)
    elif a == "attack" and ph == "play" and G["pile"] and not (me == G["turn"] and G["drawn"]):
        o, i, c = find(d["c"])
        if me == G["last"] and o is not p:
            return
        if not G["window"] or d.get("n") != G["n"] or G["snapped"]:
            penalty(p, c, "troppo tardi")
        elif value(c) != value(G["pile"][-1]):
            penalty(p, c, "carta sbagliata")
        else:
            o["cards"].pop(i)
            G["snapped"] = me != G["last"]
            discard(p, c)
            if o is not p and p["cards"]:
                G["queue"].insert(0, [me, "G", P.index(o)])
            elif not o["cards"]:
                give(o)
    elif a == "give" and G["queue"] and G["queue"][0][:2] == [me, "G"]:
        o, i, c = find(d["c"])
        if o is p:
            q = P[G["queue"].pop(0)[2]]
            q["cards"].append(p["cards"].pop(i))
            log("⇄ %s passa una carta a %s" % (p["name"], q["name"]), [q["cards"][-1][0]])
            if not p["cards"]:
                give(p)
    elif a in ("see", "swap", "skip") and G["queue"] and G["queue"][0][0] == me and G["queue"][0][1] != "G":
        kind = G["queue"][0][1]
        if a == "see" and kind == "Q":
            o, i, c = find(d["c"])
            tell(p, "Carta di %s" % o["name"], [(d["c"], c)])
            log("👁 %s guarda una carta di %s" % (p["name"], o["name"]), [d["c"]])
        elif a == "swap" and kind == "J":
            o, i, _ = find(d["c"])
            q, j, _ = find(d["c2"])
            if o is q:
                raise ValueError("Scegli due giocatori diversi")
            o["cards"][i], q["cards"][j] = q["cards"][j], o["cards"][i]
            log("⇄ CARTE SCAMBIATE tra %s e %s" % (o["name"], q["name"]), [d["c"], d["c2"]])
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
        if not p.get("bot") or ph not in ("peek", "play", "guess"):
            continue
        d = None
        known = [(value(c), u, c) for u, c in p["cards"] if u in p["seen"]]
        unknown = [u for u, _ in p["cards"] if u not in p["seen"]]
        high = max(known) if known else None
        if ph == "guess":
            if me == G["turn"] and wait > 3:
                d = {"a": "guess", "g": {u: value(c) if u in p["seen"] else 6 for u, c in p["cards"]}}
        elif ph == "peek":
            if len(p["seen"]) < 2:
                d = {"a": "peek", "c": unknown[0]}
        elif G["queue"]:
            if G["queue"][0][:2] == [me, "G"] and wait > 2:
                d = {"a": "give", "c": high[1] if high else unknown[0]}
            elif G["queue"][0][0] == me and wait > 2:
                others = [u for q in P if q is not p for u, _ in q["cards"]]
                if G["queue"][0][1] == "Q" and unknown:
                    p["seen"].append(unknown[0])
                    d = {"a": "skip"}
                elif G["queue"][0][1] == "J" and high and high[0] >= 8:
                    d = {"a": "swap", "c": high[1], "c2": random.choice(others)}
                else:
                    d = {"a": "skip"}
        else:
            match = [k for k in known if G["window"] and not G["snapped"] and value(k[2]) == value(G["pile"][-1])]
            if match and wait > 1.5 and p.get("tried") != G["n"]:
                if random.random() < 0.6:
                    d = {"a": "attack", "c": match[0][1], "n": G["n"]}
                else:
                    p["tried"] = G["n"]
            elif (me == G["last"] and G["window"] and G["dash"] is None and wait > 1.5
                  and sum(k[0] for k in known) + 6 * len(unknown) <= 8):
                d = {"a": "dash"}
            elif me == G["turn"] and not G["drawn"] and wait > 4:
                d = {"a": "draw"}
            elif me == G["turn"] and G["drawn"] and wait > 1.5:
                v = value(G["drawn"])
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
    sc = G.get("scores") if ph in ("guess", "end") else None
    shown = lambda i: bool(sc) and sc[i] is not None
    v = {"phase": ph, "me": me, "log": G["log"], "msg": p.get("msg"),
         "players": [{"name": q["name"],
                      "cards": [[u, code(c) if shown(i) else ""] for u, c in q.get("cards", [])],
                      "score": sc[i] if shown(i) else None} for i, q in enumerate(P)],
         "chat": CHAT}
    if ph != "lobby":
        v.update(candash=G["window"] and G["last"] == me and G["dash"] is None, turn=G["turn"], n=G["n"], dash=G["dash"], winners=G["winners"], ev=G.get("ev", []), mode=G["mode"], votes=len(G["votes"]), voted=me in G["votes"],
                 humans=sum(1 for q in P if not q.get("bot")),
                 top=code(G["pile"][-1]) if G["pile"] else None,
                 drawn=code(G["drawn"]) if G["drawn"] and G["turn"] == me else None,
                 ability=G["queue"][0] if G["queue"] else None)
    return v


PAGE = r"""<!DOCTYPE html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>DASH</title><style>
body{margin:0;padding:12px;background:#10231c;color:#fff;font:16px system-ui,sans-serif}
button,input,select{font:inherit;padding:10px 14px;border-radius:8px;border:0;margin:3px}
button{background:#ffd23f;color:#111;font-weight:700}
.card{width:64px;height:90px;background:#fff;color:#111;padding:0;vertical-align:top;position:relative}
.card img,.big img{width:100%;height:100%;display:block;border-radius:6px}
.card span{position:absolute;bottom:2px;left:2px;background:#111;color:#fff;font-size:12px;padding:0 5px;border-radius:4px}
.big{display:inline-block;width:100px;height:140px;margin:4px 14px;text-align:center;vertical-align:top}
.table{position:sticky;top:0;z-index:2;background:#07140f;border:2px solid #ffd23f;border-radius:12px;text-align:center;padding:8px;margin:8px 0}
.big.pile{width:120px;height:168px;font-weight:800;font-size:12px;color:#ffd23f;margin-bottom:20px}
#cbtn{position:fixed;right:10px;bottom:10px;z-index:5}
#chat{position:fixed;left:8px;right:8px;bottom:64px;max-width:420px;margin-left:auto;background:#07140f;border:2px solid #3df;border-radius:12px;padding:8px;z-index:5}
#chat[hidden]{display:none}#msgs{height:180px;overflow-y:auto}#emo button{background:none;font-size:24px;padding:4px}#ct{width:60%}
.win{background:#ffd23f;color:#111;border-radius:16px;padding:18px;text-align:center;margin:8px 0}.win h1{margin:4px}body{padding-bottom:70px!important}
#banner{font-size:26px;font-weight:800;text-align:center;padding:14px;border-radius:12px;background:#345;margin:6px 0}
#banner.me{background:#ffd23f;color:#111;animation:p 1s infinite}@keyframes p{50%{background:#ff8c1a}}
.sel{outline:4px solid #3df}
.pl{border:2px solid #355;border-radius:10px;padding:8px;margin:8px 0}.turn{border:5px solid #ffd23f;background:#2c4a36}
#msg{color:#3df;font-size:20px;font-weight:700;min-height:26px}small{opacity:.7}
body{background:radial-gradient(ellipse at top,#1f7a55,#0b3325 55%,#04140f) fixed;min-height:100vh;font-family:"Trebuchet MS",system-ui,sans-serif}
h2{font:italic 900 48px Georgia,serif;text-align:center;letter-spacing:10px;margin:4px;color:#ffd96a;text-shadow:0 3px 0 #8a5a00,0 0 24px #ffb30088}
button{background:linear-gradient(#ffe27a,#f2a900);box-shadow:0 4px 0 #8a5a00}button:active{transform:translateY(3px);box-shadow:none}
input,select{background:#f4f0e0;color:#111}#banner{border:2px solid #ffd96a;letter-spacing:2px;text-transform:uppercase}
.pl{background:#0006;border:2px solid #ffffff22;border-radius:18px;text-align:center;box-shadow:0 6px 18px #0008}.pl>div:first-child{font:700 19px Georgia,serif;color:#ffd96a;margin-bottom:6px}
.turn{border:4px solid #ffd23f;box-shadow:0 0 24px #ffd23f99}
.grid{display:grid;grid-template-columns:72px 72px;gap:10px;justify-content:center}
.card{margin:0;width:72px;height:100px;border-radius:7px;background:none;box-shadow:0 4px 10px #000a;border:0}
.slot{width:72px;height:100px;border:2px dashed #fff3;border-radius:7px}
.hl{animation:hl .6s 7 alternate;outline:5px solid #3df}@keyframes hl{to{transform:scale(1.16) rotate(3deg);outline-color:#ff3d8b}}
.cell select{width:72px;margin:4px 0;padding:4px}
#toast{position:fixed;top:30%;left:8px;right:8px;z-index:9;pointer-events:none;text-align:center}
#toast div{display:inline-block;background:#04140ff2;border:3px solid #ffd23f;border-radius:14px;padding:12px 20px;margin:4px;font-size:22px;font-weight:800;animation:pop .35s}
@keyframes pop{from{transform:scale(.4);opacity:0}}
.hist{background:#0006;border-radius:12px;padding:10px;font-size:14px;line-height:1.7;margin-top:12px}
#cbtn.new::after{content:"";position:absolute;top:-6px;right:-4px;width:18px;height:18px;border-radius:50%;background:#ff1f1f;border:2px solid #fff}
#snd{position:fixed;left:10px;bottom:10px;z-index:5}
body.t1{background:radial-gradient(ellipse at top,#4b1d8f,#160a33 55%,#05020f) fixed}body.t2{background:radial-gradient(ellipse at top,#9c2438,#3d0a15 55%,#120205) fixed}body.t3{background:radial-gradient(ellipse at top,#176b9c,#08263d 55%,#020b14) fixed}
.t1 img[alt=back]{filter:hue-rotate(260deg)}.t2 img[alt=back]{filter:hue-rotate(340deg) saturate(1.5)}.t3 img[alt=back]{filter:hue-rotate(200deg)}
#thm{position:fixed;left:70px;bottom:10px;z-index:5}
.conf{position:fixed;top:-20px;z-index:8;pointer-events:none;font-size:24px;animation:fall 3s linear forwards}@keyframes fall{to{transform:translateY(105vh) rotate(720deg)}}
</style><h2>DASH</h2><div id="msg"></div><div id="toast"></div><button id="snd">🔊</button><button id="thm">🎨</button><div id="app"></div>
<button id="cbtn">💬 Chat</button><div id="chat" hidden><div id="msgs"></div><div id="emo"></div><input id="ct" maxlength="200" placeholder="Scrivi..."><button id="cs">Invia</button></div><script>
let room=location.hash.slice(1),tok=localStorage.getItem("dash"+room)||"",S,first=null,lastMsg="",old="",timer,rev={},rt;
function pic(code,parent){const m=el("img","",parent);m.alt=code;m.src="https://deckofcardsapi.com/static/img/"+code+".png";m.onerror=()=>m.replaceWith(code)}
function big(label,code,parent){const d=el("div",label,parent,null,"big");pic(code,d)}
const $=i=>document.getElementById(i);
function el(tag,text,parent,fn,cls){const e=document.createElement(tag);e.textContent=text||"";if(fn)e.onclick=fn;if(cls)e.className=cls;parent.appendChild(e);return e}
function flash(t){$("msg").textContent=t;clearTimeout(timer);timer=setTimeout(()=>$("msg").textContent="",6000)}
async function send(d){try{const r=await(await fetch("/api",{method:"POST",body:JSON.stringify({room,...d,tok})})).json();
 if(r.tok){tok=r.tok;room=r.room;localStorage.setItem("dash"+room,tok);history.replaceState(null,"","#"+room)}
 if(r.error)flash(r.error);
 if(r.rooms)rooms(r.rooms);
 if(r.state){S=r.state;render()}else if(r.join){S=null;join()}}catch(e){flash("Connessione persa...")}}
function leave(){if(!confirm("Uscire dalla stanza? Se la partita è in corso verrà annullata."))return;send({a:"leave"}).then(()=>{localStorage.removeItem("dash"+room);history.replaceState(null,"",location.pathname);location.reload()})}
function rooms(list){const b=$("rooms");if(!b)return;b.textContent="";if(!list.length)el("p","Nessuna stanza pubblica in attesa.",b);list.forEach(r=>el("button","Entra da "+r[1]+" ("+r[2]+"/12) · "+r[0],b,()=>send({a:"join",name:$("nm").value,room:r[0]})))}
setInterval(()=>{if($("rooms"))send({a:"list"})},4000);
function join(){if($("nm"))return;old="";const a=$("app");a.textContent="";const i=el("input","",a);i.id="nm";i.placeholder="Il tuo nome";
 const pv=el("input","",el("label"," Stanza privata ",a));pv.type="checkbox";el("button","Crea stanza",a,()=>send({a:"create",name:i.value,private:pv.checked}));el("p","oppure entra con un codice:",a);
 const c=el("input","",a);c.placeholder="Codice";c.value=room;c.maxLength=4;el("button","Entra",a,()=>send({a:"join",name:i.value,room:c.value.toUpperCase()}));el("h3","Stanze aperte",a);el("div","",a).id="rooms";send({a:"list"})}
function tap(pi,uid){const q=S.ability,mine=pi===S.me;
 if(S.phase==="peek"){if(mine)send({a:"peek",c:uid})}
 else if(S.phase!=="play")return;
 else if(q&&q[0]===S.me){if(q[1]==="Q")send({a:"see",c:uid});else if(q[1]==="G"){if(mine)send({a:"give",c:uid})}else if(!first){first=uid;old="";render()}else{send({a:"swap",c:first,c2:uid});first=null}}
 else if(S.drawn){if(mine)send({a:"replace",c:uid})}
 else if(S.n)send({a:"attack",c:uid,n:S.n})}
function render(){
 if(S.msg&&S.msg[0]!==lastMsg){lastMsg=S.msg[0];flash(S.msg[1]);rev=S.msg[2]||{};clearTimeout(rt);rt=setTimeout(()=>{rev={};old="";render()},6000)}
 chat();events();fx();const key=JSON.stringify([{...S,chat:0},first,rev,hl]);if(key===old)return;old=key;
 const a=$("app"),host=S.me===0;const sel=$("jo")?$("jo").value:"4";a.textContent="";
 const startBtn=()=>{el("span"," Jolly: ",a);const s=el("select","",a);s.id="jo";[4,3,2,1,0].forEach(n=>el("option",n,s));s.value=sel;el("span"," Regole: ",a);const r=el("select","",a);[["trad","Tradizionale"],["fiore","Fiore (dichiari le carte)"]].forEach(x=>el("option",x[1],r).value=x[0]);r.value=md;r.onchange=()=>md=r.value;el("button","Inizia partita",a,()=>send({a:"start",jolly:s.value,mode:md}))};
 const kick=(i,d)=>el("button","✕ Caccia",d,()=>{if(S.phase==="lobby"||confirm("La partita in corso verrà annullata. Continuare?"))send({a:"kick",i})});
 el("button","← Esci dalla stanza",a,leave);
 el("p","Stanza "+S.room+(S.mode?" · Regole "+(S.mode==="trad"?"tradizionali":"Fiore"):""),a);
 if(S.phase==="lobby"){el("button","Copia link invito",a,()=>navigator.clipboard.writeText(location.href).then(()=>flash("Link copiato")));
  S.players.forEach((p,i)=>{const d=el("div",p.name+" ",a,null,"pl");if(host&&i)kick(i,d)});
  if(host){startBtn();el("button","Aggiungi bot",a,()=>send({a:"bot"}))}else el("p","In attesa che l'host avvii...",a);return}
 if(host&&S.phase!=="end")el("button","Annulla partita",a,()=>{if(confirm("Annullare la partita?"))send({a:"abort"})});
 const mine=S.turn===S.me,q=S.ability;
 if(S.phase==="end"){const w=el("div","",a,null,"win");el("h1",S.winners.includes(S.me)?(S.winners.length>1?"🏆 HAI PAREGGIATO IN TESTA!":"🏆 HAI VINTO!"):"🏆 HA VINTO "+S.winners.map(i=>S.players[i].name).join(" e ")+"!",w);
  S.players.map((p,i)=>i).sort((x,y)=>S.players[x].score-S.players[y].score).forEach(i=>el("div",(S.winners.includes(i)?"👑 ":"")+S.players[i].name+": "+S.players[i].score+" punti",w));
  el("button",(S.voted?"In attesa degli altri":"Rigioca")+" ("+S.votes+"/"+S.humans+")",a,()=>send({a:"again"}));
  if(host){if(S.winners.length>1)el("button","Spareggio Marceca",a,()=>send({a:"marceca"}));el("button","Torna in sala",a,()=>send({a:"abort"}))}}
 else if(S.phase==="guess"){const b=el("div",mine?"DICHIARA LE TUE CARTE":S.players[S.turn].name+" sta dichiarando",a);b.id="banner";
  if(mine){b.className="me";el("p","Per ogni posizione scegli quanto vale (carte coperte):",a);
   el("p","-1 Jolly · 0 K rosso · 11 J · 12 Q · 13 K nero",a);el("button","Conferma",a,()=>{if(S.players[S.me].cards.some(c=>!(c[0] in gs)||gs[c[0]]==="?"))flash("Scegli un valore per ogni carta");else send({a:"guess",g:gs})})}}
 else{const b=el("div",S.phase==="peek"?"Tocca 2 delle tue carte per guardarle":mine?"TOCCA A TE!":"Turno di "+S.players[S.turn].name,a);b.id="banner";if(mine&&S.phase==="play")b.className="me";
  if(S.dash!==null)el("p","DASH chiamato da "+S.players[S.dash].name+": ultimo giro",a)}
 if(S.phase==="play"){
  const t2=el("div","",a,null,"table");const sc=el("div","ULTIMA SCARTATA",t2,null,"big pile");if(S.top)pic(S.top,sc);else el("p","nessuna",sc);if(S.drawn)big("Hai pescato",S.drawn,t2);
  if(q){const t={Q:"tocca una carta da guardare",J:"tocca due carte di giocatori diversi",G:"tocca una TUA carta da passare a "+(S.players[q[2]]||{}).name};el("p",q[0]===S.me?t[q[1]]:S.players[q[0]].name+" sta usando "+(q[1]==="G"?"l'attacco":q[1]),a);if(q[0]===S.me&&q[1]!=="G")el("button","Salta abilità",a,()=>{first=null;send({a:"skip"})})}
  else if(mine&&!S.drawn){el("button",S.dash===S.me?"Scopri le carte":"Pesca",a,()=>send({a:"draw"}));}
  if(S.candash)el("button","DASH! (chiudo il mio turno)",a,()=>send({a:"dash"}));
  if(S.drawn){el("p","Per SCAMBIARE tocca una tua carta, oppure:",a);el("button","Scarta la pescata",a,()=>send({a:"throw"}))}}
 S.players.map((p,i)=>i).sort((x,y)=>(y===S.me)-(x===S.me)).forEach(i=>{const p=S.players[i],turn=S.phase==="play"&&S.turn===i,d=el("div","",a,null,"pl"+(turn?" turn":""));
  el("div",(turn?"▶ ":"")+p.name+(i===S.me?" (tu)":"")+(p.score===null?"":": "+p.score+" punti"),d);if(host&&i)kick(i,d);
  const g=el("div","",d,null,"grid"),m=Object.fromEntries(p.cards.map(c=>[c[0],c]));
  let sl=S.phase==="peek"?[]:(slots[i+p.name]||[]).map(u=>m[u]?u:null);
  p.cards.forEach(c=>{if(!sl.includes(c[0])){const f=sl.indexOf(null);if(f<0)sl.push(c[0]);else sl[f]=c[0]}});
  while(sl.length>4&&sl[sl.length-1]===null)sl.pop();slots[i+p.name]=sl;
  for(let n=0;n<Math.max(4,sl.length);n++){const u=sl[n],cell=el("div","",g,null,"cell");if(!u){el("div","",cell,null,"slot");continue}
   const k=el("button","",cell,()=>tap(i,u),"card"+(first===u?" sel":"")+(hl[u]?" hl":""));pic(m[u][1]||rev[u]||"back",k);
   if(S.phase==="guess"&&i===S.me&&S.turn===S.me){const s=el("select","",cell);el("option","?",s);for(let v=-1;v<=13;v++)el("option",v,s);s.value=gs[u]??"?";s.onchange=()=>gs[u]=s.value}}});
 const h=el("div","📜 Cronologia",a,null,"hist");S.log.slice().reverse().forEach(t=>el("div",t,h))}
let gs={},seen=0,ck="",md="fiore",slots={},hl={},lastEv=null,ac=null,mute=false;
function tone(f,len,at,type){if(!ac||mute)return;const o=ac.createOscillator(),g=ac.createGain(),t=ac.currentTime+at;o.type=type||"triangle";o.frequency.value=f;g.gain.setValueAtTime(.2,t);g.gain.exponentialRampToValueAtTime(.001,t+len);o.connect(g);g.connect(ac.destination);o.start(t);o.stop(t+len)}
function sound(t){if(t.includes("DASH"))[523,659,784,1047].forEach((f,i)=>tone(f,.4,i*.13,"square"));else if(t.includes("PENALIT"))tone(110,.6,0,"sawtooth");else if(t.includes("⇄")){tone(440,.15,0);tone(880,.2,.15)}else if(t.includes("scarta")){tone(300,.08,0,"square");tone(180,.12,.06)}else tone(660,.15,0)}
document.addEventListener("click",()=>{if(!ac)ac=new(window.AudioContext||window.webkitAudioContext)();ac.resume()});
let theme=+localStorage.getItem("dtheme")||0;document.body.className="t"+theme;
$("thm").onclick=()=>{theme=(theme+1)%4;document.body.className="t"+theme;localStorage.setItem("dtheme",theme)};
let wasMine=false,wasEnd=false;
function fx(){const mine=S.phase==="play"&&S.turn===S.me,end=S.phase==="end";
 if(mine&&!wasMine){tone(784,.12,0);tone(1047,.25,.12);if(navigator.vibrate)navigator.vibrate(150)}
 if(end&&!wasEnd){const won=S.winners.includes(S.me);(won?[523,659,784,1047,1319]:[392,330,262]).forEach((f,i)=>tone(f,.35,i*.15));
  if(won)for(let i=0;i<60;i++){const c=el("div",["🎉","✨","🃏","👑"][i%4],document.body,null,"conf");c.style.left=Math.random()*96+"vw";c.style.animationDelay=Math.random()*1.5+"s";setTimeout(()=>c.remove(),5000)}}
 wasMine=mine;wasEnd=end}
$("snd").onclick=()=>{mute=!mute;$("snd").textContent=mute?"🔇":"🔊"};
function events(){const ev=S.ev||[];if(lastEv===null){lastEv=ev.length?ev[ev.length-1][0]:0;return}
 ev.filter(e=>e[0]>lastEv).forEach(e=>{lastEv=e[0];sound(e[1]);const d=el("div",e[1],el("p","",$("toast")));setTimeout(()=>d.parentNode.remove(),3200);
  e[2].forEach(u=>{hl[u]=true;setTimeout(()=>{delete hl[u];old="";render()},4200)})})}
function chat(){const k=JSON.stringify(S.chat);const open=!$("chat").hidden;if(k!==ck){ck=k;const m=$("msgs");m.textContent="";S.chat.forEach(x=>el("div",x[0]+": "+x[1],m));m.scrollTop=m.scrollHeight;if(!open&&S.chat.length){$("cbtn").className="new";tone(1200,.1,0,"sine")}}}
function say(t){if(t.trim())send({a:"chat",text:t})}
$("cbtn").onclick=()=>{$("chat").hidden=!$("chat").hidden;$("cbtn").className="";$("msgs").scrollTop=9999};
["😂","😎","😱","😡","👏","🔥","🤡","🃏"].forEach(e=>el("button",e,$("emo"),()=>say(e)));
$("cs").onclick=()=>{say($("ct").value);$("ct").value=""};
$("ct").onkeydown=e=>{if(e.key==="Enter")$("cs").onclick()};
async function poll(){await send({a:"state"});setTimeout(poll,700)}
poll();
</script>"""


def room_empty(k):
    """Vera se nella stanza non c'e' piu' nessuna persona."""
    return k in ROOMS and all(q.get("bot") for q in ROOMS[k]["P"])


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
        global P, G, CHAT
        out = {}
        try:
            d = json.loads(self.rfile.read(min(int(self.headers["Content-Length"]), 4000)))
            with LOCK:
                code_ = str(d.get("room", "")).upper()[:4]
                new = None
                if d.get("a") == "list":
                    out["rooms"] = [[k, r["P"][0]["name"], len(r["P"])] for k, r in ROOMS.items()
                                    if r["P"] and not r["private"] and r["G"]["phase"] == "lobby"
                                    and len(r["P"]) < 12 and time.time() - r["used"] < 60][:20]
                if d.get("a") in ("create", "join"):
                    n = str(d.get("name", "")).strip()[:16]
                    if not n:
                        raise ValueError("Scrivi il tuo nome")
                    new = {"tok": secrets.token_hex(8), "name": n, "cards": []}
                if d.get("a") == "create":
                    for k in [k for k, r in ROOMS.items() if time.time() - r["used"] > 7200]:
                        del ROOMS[k]
                    if len(ROOMS) >= 50:
                        raise ValueError("Troppe stanze aperte, riprova piu' tardi")
                    code_ = "".join(secrets.choice("ABCDEFGHJKLMNPQRSTUVWXYZ") for _ in range(4))
                    ROOMS[code_] = {"P": [], "G": {"phase": "lobby", "log": []}, "CHAT": [], "used": time.time(),
                                    "private": bool(d.get("private"))}
                room = ROOMS.get(code_)
                if d.get("a") == "list":
                    pass
                elif not room:
                    if d.get("a") == "join":
                        raise ValueError("Stanza inesistente")
                    out["join"] = True
                else:
                    room["used"] = time.time()
                    P, G, CHAT = room["P"], room["G"], room["CHAT"]
                    p = next((q for q in P if q["tok"] == d.get("tok")), None)
                    if not p and new:
                        if G["phase"] != "lobby" or len(P) >= 12:
                            raise ValueError("Quella partita e' gia' iniziata o piena: premi Crea stanza per farne una tua")
                        p = new
                        P.append(p)
                        out.update(tok=p["tok"], room=code_)
                    if p:
                        try:
                            act(p, d)
                            if d.get("a") not in ("state", "chat"):
                                G["t"] = time.time()
                            elif p in P:
                                bot_tick()
                        except ValueError as e:
                            out["error"] = str(e)
                    if p in P:
                        out["state"] = dict(view(p), room=code_)
                    else:
                        out["join"] = True
                if d.get("a") == "leave" and room_empty(code_):
                    del ROOMS[code_]
        except Exception as e:
            out["error"] = str(e)
        self.reply(json.dumps(out).encode())

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8080"))
    print("DASH acceso sulla porta %d" % port)
    ThreadingHTTPServer(("0.0.0.0", port), H).serve_forever()

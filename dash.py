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
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "index.html"), "rb") as f:
            self.reply(f.read(), "text/html")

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

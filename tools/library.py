#!/usr/bin/env python3
"""過去に選んだ曲の台帳（library.json）を扱う。

  candidates DATE  その日に使える過去の曲を、使うべき順に表示する
  check            today.json を検査する（問題があれば終了コード 1）
  season 種類 [ID …]  今日の新しい曲のうち、季節・イベント向けの曲に印を付ける（1曲もなければ season none）
                   印の付いた曲は、その時期だけ使える。種類は SEASONS を参照。any は「いつでも使える」
  prepare          next.json（前の日にユーザーが先に聴いて👍/🚫を付けた候補）から today.json を作る
  check-next       next.json を today.json と同じ決まりで検査する
  update           today.json の内容を library.json と history.json に記録する（同じ日は上書き）

next.json: today.json と同じ形。date は使う日（翌日）。新しい曲を多めにして40曲より多く入れる。古い日付のものは無視される。

library.json: {"tracks": {"動画ID": {"title", "artist", "day": 最初に選ばれた曜日(月=0), "dates": [使った日]}}}
"""
import collections
import datetime as dt
import json
import os
import re
import sys

os.chdir(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
GOOD_MAX = 10    # 過去の曲のうち👍の曲は1日10曲まで（残りは👍のない曲に回す）
TARGET = 40      # 1日の曲数の目標
GAP = 7          # 過去の曲は、前回から7日以上あける
NEW_GAP_KEEP = 30  # history.json に残す日数
NAMES = ["Lo-fi / Chill", "Jazz", "Instrumental", "Café Music & Acoustic", "Pop",
         "Movie & Anime", "Bossa Nova & Soft Soul"]
NEAR = {0: [1], 1: [6, 0], 2: [5], 3: [4, 6], 4: [3], 5: [2], 6: [1, 3]}


# 種類: (呼び名, 始まり, 終わり)。この期間の外では使えない
SEASONS = {
    "xmas": ("クリスマス", "12-01", "12-25"), "newyear": ("年末年始", "12-26", "01-07"),
    "winter": ("冬", "12-01", "02-29"), "valentine": ("バレンタイン", "02-01", "02-14"),
    "whiteday": ("ホワイトデー", "03-01", "03-14"), "spring": ("春", "03-01", "05-31"),
    "rainy": ("梅雨", "06-01", "07-15"), "summer": ("夏", "07-01", "08-31"),
    "autumn": ("秋", "09-01", "11-30"), "halloween": ("ハロウィン", "10-01", "10-31"),
}
# 印がなくても、曲名からクリスマスの曲と分かるもの
XMAS = re.compile(r"christmas|x[’']?mas|\bsanta\b(?! (?:monica|fe|cruz|lucia))|mistletoe|sleigh|jingle|let it snow"
                  r"|winter wonderland|tannenbaum|silent night|\bno[eë]l\b|navidad|rudolph|クリスマス|サンタ(?!ナ)|聖夜|きよしこの夜", re.I)


# ユーザーの希望で、決まった動画だけを使うアーティスト: (名前の書き方, 使ってよい動画ID, 説明)
ONLY = [(re.compile(r"星野\s*源|gen\s*hoshino|hoshino\s*gen", re.I), {"jhOVibLEDhA"}, "星野源は「恋」（jhOVibLEDhA）だけ")]


def not_allowed(i, artist):
    return next((text for pat, ok, text in ONLY if pat.search(artist) and i not in ok), None)


def season_of(lib, i, title):
    s = lib.get("seasons", {}).get(i)
    return s if s else ("xmas" if XMAS.search(title) else None)


def in_season(kind, date):
    if kind not in SEASONS:
        return True
    _, a, b = SEASONS[kind]
    d = date[5:]
    return a <= d <= b if a <= b else (d >= a or d <= b)


def load(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default


def save(path, data):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
        f.write("\n")


def last_before(entry, date):
    return max((d for d in entry["dates"] if d < date), default=None)


def days(a, b):
    return (dt.date.fromisoformat(b) - dt.date.fromisoformat(a)).days


def votes():
    v = load("votes.json", {"tracks": {}})["tracks"]
    return ({i for i, x in v.items() if x.get("remove", 0) > 0},
            {i for i, x in v.items() if x.get("good", 0) > 0})


REASONS = {
    "voice": "声が気になる → 声の質や入り方が似た曲、声ネタの目立つ曲も避ける",
    "sound": "音が不快・激しい → 音作り（不協和音、歪み、強いドラムなど）が似た曲も避ける",
    "slow": "ゆったりしすぎ → 同じくらい遅く、しっとりした曲も避ける",
    "extra": "台詞・歓声・宣伝が入るなど動画の問題 → その動画だけ避ける。曲は嫌いではないので、同じ曲の問題のない公式音源は使ってよい",
    "blocked": "再生できない（日本で再生できない、埋め込み不可など） → その動画だけ避ける。曲は嫌いではないので、同じ曲の再生できそうな別の公式動画（再生回数がはっきり多い本線の動画）は使ってよい。同じチャンネル・同じ種類のアップロード（自動生成のオーディオなど）が続けて再生できないときは、そのチャンネルの動画も避ける",
    "unofficial": "公式ではない（第三者のチャンネルの動画） → その動画と、同じチャンネルのほかの動画を避ける。曲は嫌いではないので、本人・レーベルなどの公式チャンネルと確認できた同じ曲の動画は使ってよい",
    "only": "この曲だけ（理由なしも同じ） → その曲と、同じ曲の別バージョンだけ避ける。似た曲や傾向には広げない",
}


def ban_guide():
    v = load("votes.json", {"tracks": {}})["tracks"]
    print("\n## 🚫の読み方（ユーザーの希望。「🚫の曲の特徴に近い曲も避ける」という指示は、次のように理由ごとに読み替える）")
    print("- 番宣・コメントに注意：曲の前後に、番宣、特典映像の予告、本人のコメントや台詞が入る動画は使わない。"
          "タイトルに Trailer・予告・特典・告知とあるもの、曲の長さより動画が明らかに長いものは疑う。"
          "番宣を入れがちなアーティストは、公式オーディオ版（「- トピック」チャンネルなど）を先に探す。")
    for _, _, text in ONLY:
        print(f"- {text}使う。ほかの曲は、別の公式音源でも選ばない（この決まりは、下の「ほかの曲までは避けない」より優先）。")
    print("- Short Version・ショート版・途中でフェードアウトする短縮版は使わない。today.json の曲名に省略して書いても、YouTubeの元のタイトルで確かめる。")
    print("- どの理由でも、同じアーティストのほかの曲までは避けない。選曲ルールのNGは、🚫と関係なく今までどおり守る。")
    for key, text in REASONS.items():
        rows = [f"{x['title']} / {x['artist']}" + (f"〔{x['note']}〕" if x.get("note") else "") for x in v.values()
                if x.get("remove", 0) > 0 and (x.get("reason") if x.get("reason") in REASONS else "only") == key]
        print(f"- {text}\n    {len(rows)}曲：" + "、".join(rows))


def reviewed_draft(date):
    """その日のために用意された候補（next.json）。無ければ None"""
    n = load("next.json", None)
    return n if n and n.get("date") == date and n.get("tracks") else None


def draft_guide(date):
    if reviewed_draft(date):
        print(f"## ★ {date} の候補は、前の日にユーザーが先に聴いて👍/🚫を付けてある（next.json）")
        print("- 新しい曲を探す前に `python3 tools/library.py prepare` を実行する。🚫の曲を除いた40曲までの today.json ができる。")
        print("- できた today.json をそのまま使い、曲を入れ替えない。40曲に足りない分だけ、いつもの決まりで足す。40曲あれば、新しい曲は探さない。")
        print("- そのあとの check、update、commit、push、動画チェックは、いつもどおり行う。\n")


def prepare():
    date = dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).date().isoformat()
    n = reviewed_draft(date)
    if not n:
        sys.exit(f"{date} の候補（next.json）はない。いつもどおり選ぶ")
    lib = load("library.json", {"tracks": {}})
    ng, good = votes()
    new, past, liked = [], [], 0
    for x in sorted(n["tracks"], key=lambda x: x["id"] not in good):   # 👍を先に
        last = last_before(lib["tracks"][x["id"]], date) if x["id"] in lib["tracks"] else None
        if (x["id"] in ng or not_allowed(x["id"], x["artist"]) or (last and days(last, date) < GAP)
                or not in_season(season_of(lib, x["id"], x["title"]), date)):
            continue
        if last is None:
            new.append(x)
        elif x["id"] not in good or liked < GOOD_MAX:
            liked += x["id"] in good
            past.append(x)
    new = new[:max(20, TARGET - len(past))]
    tracks = new + past[:TARGET - len(new)]
    save("today.json", {"date": date, "theme": n["theme"], "tracks": tracks})
    lib["season_reviewed"] = {"date": date, "ids": [x["id"] for x in tracks]}
    save("library.json", lib)
    print(f"確認済みの候補から today.json を作りました：全{len(tracks)}曲（新しい曲 {len(new)}、過去の曲 {len(tracks) - len(new)}）")
    if len(tracks) < TARGET:
        print(f"あと{TARGET - len(tracks)}曲を、いつもの決まりで足す")


def candidates(date):
    draft_guide(date)
    full = load("library.json", {"tracks": {}})
    lib, off = full["tracks"], 0
    ng, good = votes()
    wd = dt.date.fromisoformat(date).weekday()
    for rank, day in enumerate([wd] + NEAR[wd]):
        rows = []
        for i, e in lib.items():
            last = last_before(e, date)
            if i in ng or not_allowed(i, e["artist"]) or e["day"] != day or last is None or days(last, date) < GAP:
                continue
            if not in_season(season_of(full, i, e["title"]), date):
                off += 1
                continue
            rows.append((i in good, len(e["dates"]), last, i, e))
        kind = "同じテーマ" if rank == 0 else "近いテーマ（同じテーマで足りないときだけ）"
        print(f"\n## {kind}：{NAMES[day]}　{len(rows)}曲")
        # 👍の曲は、しばらく流れていない順に回す。👍のない曲は、使用回数が少ない順、次に古い順
        liked = sorted((r for r in rows if r[0]), key=lambda r: (r[2], r[1], r[3]))
        plain = sorted((r for r in rows if not r[0]), key=lambda r: (r[1], r[2], r[3]))
        for title, group in ((f"👍の曲（上から順に。近いテーマの分も合わせて1日{GOOD_MAX}曲まで）", liked),
                             ("👍のない曲（上から順に。過去の曲20曲の残りをここから選ぶ）", plain)):
            print(f"### {title}　{len(group)}曲")
            for _, n, last, i, e in group:
                print(f"{i}  {e['title']} / {e['artist']}  （使用{n}回、前回{last}）")
    print(f"\n（ほかに、時期が合わない季節の曲 {off}曲は表示していない）")
    ban_guide()


def season(kind, ids):
    if kind not in SEASONS and kind not in ("none", "any"):
        sys.exit("種類は次のどれか: none any " + " ".join(SEASONS))
    t, lib = load("today.json", None), load("library.json", {"tracks": {}})
    nx = load("next.json", None)
    if nx and nx["date"] <= t["date"]:
        nx = None
    known = set(lib["tracks"]) | {x["id"] for x in t["tracks"] + (nx["tracks"] if nx else [])}
    bad = [i for i in ids if i not in known]
    if bad:
        sys.exit("today.json にも台帳にもない動画ID: " + " ".join(bad))
    if kind != "none":
        for i in ids:
            lib.setdefault("seasons", {})[i] = kind
    lib["season_reviewed"] = {"date": t["date"], "ids": [x["id"] for x in t["tracks"]]}
    if nx:
        lib["season_reviewed_next"] = {"date": nx["date"], "ids": [x["id"] for x in nx["tracks"]]}
    save("library.json", lib)
    print("印を付けました:", kind, " ".join(ids))


def check(path="today.json"):
    errs, warns = [], []
    t = load(path, None)
    full = load("library.json", {"tracks": {}})
    lib = full["tracks"]
    rv = full.get("season_reviewed" if path == "today.json" else "season_reviewed_next", {})
    reviewed = set(rv.get("ids", [])) if rv.get("date") == t["date"] else set()
    pending = []
    ng, good = votes()
    if set(t) != {"date", "theme", "tracks"}:
        errs.append(path + " のキーは date / theme / tracks だけにする")
    ids = [x["id"] for x in t["tracks"]]
    for i, n in collections.Counter(ids).items():
        if n > 1:
            errs.append(f"{i}: 同じ曲が{n}回入っている")
    past = liked = 0
    for x in t["tracks"]:
        name = f"{x['id']} {x.get('title')} / {x.get('artist')}"
        if set(x) != {"id", "title", "artist"}:
            errs.append(f"{name}: キーは id / title / artist だけにする")
        if not re.fullmatch(r"[A-Za-z0-9_-]{11}", x["id"]):
            errs.append(f"{name}: 動画IDの形式が違う")
        only = not_allowed(x["id"], x["artist"])
        if only:
            errs.append(f"{name}: {only}。ほかの曲は、別の公式音源でも使わない")
        if x["id"] in ng:
            errs.append(f"{name}: 🚫が付いている")
        last = last_before(lib[x["id"]], t["date"]) if x["id"] in lib else None
        kind = season_of(full, x["id"], x["title"])
        if not in_season(kind, t["date"]):
            errs.append(f"{name}: {SEASONS[kind][0]}の曲なので、今の時期は使わない")
        if not last and x["id"] not in reviewed:
            pending.append(x["id"])
        if last:
            past += 1
            liked += x["id"] in good
            if days(last, t["date"]) < GAP:
                errs.append(f"{name}: 前回（{last}）から{GAP}日たっていない")
    for a, n in collections.Counter(x["artist"] for x in t["tracks"]).items():
        if n > 3:
            errs.append(f"{a}: 同じアーティストが{n}曲（3曲まで）")
    if pending:
        errs.append(f"新しい曲{len(pending)}曲の季節の印がまだ。クリスマス・雪・桜など、その時期にしか合わない曲があれば "
                    "`python3 tools/library.py season 種類 動画ID …` を種類ごとに実行する（種類: " +
                    "、".join(f"{k}={v[0]}" for k, v in SEASONS.items()) +
                    "）。1曲もなければ `python3 tools/library.py season none`。曲名に夏などの言葉があるだけで、いつ聴いても合う曲には付けない")
    if liked > GOOD_MAX:
        errs.append(f"過去の曲に👍の曲が{liked}曲ある（{GOOD_MAX}曲まで。超えた分は👍のない曲に替える）")
    print(f"{t['date']} {t['theme']}：全{len(ids)}曲（新しい曲 {len(ids) - past}、過去の曲 {past}、うち👍 {liked}）")
    n = reviewed_draft(t["date"]) if path == "today.json" else None
    if n:
        ok = [x["id"] for x in n["tracks"] if x["id"] not in ng]
        if len(set(ok) & set(ids)) < min(TARGET, len(ok)) * 0.8:
            errs.append("ユーザーが先に聴いて確認した候補（next.json）が使われていない。`python3 tools/library.py prepare` で作り直す")
    if len(ids) < TARGET:
        warns.append("40曲に届いていない（合う曲が足りない日はこのままでよい）")
    for w in warns:
        print("注意:", w)
    for e in errs:
        print("NG:", e)
    return 1 if errs else 0


def update():
    t = load("today.json", None)
    date, wd = t["date"], dt.date.fromisoformat(t["date"]).weekday()
    lib = load("library.json", {"tracks": {}})
    tr = lib["tracks"]
    for e in tr.values():                      # 同じ日の記録をいったん消してから入れ直す
        e["dates"] = [d for d in e["dates"] if d != date]
    for x in t["tracks"]:
        e = tr.setdefault(x["id"], {"title": x["title"], "artist": x["artist"], "day": wd, "dates": []})
        e["dates"] = sorted(e["dates"] + [date])
    lib["tracks"] = {i: e for i, e in tr.items() if e["dates"]}
    save("library.json", lib)
    h = load("history.json", {"entries": []})
    keep = [e for e in h["entries"] if e["date"] != date and days(e["date"], date) <= NEW_GAP_KEEP]
    keep.append({"date": date, "ids": [x["id"] for x in t["tracks"]]})
    save("history.json", {"entries": sorted(keep, key=lambda e: e["date"])})
    print(f"記録しました：{date} {len(t['tracks'])}曲、台帳は全{len(lib['tracks'])}曲")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "candidates" and len(sys.argv) == 3:
        candidates(sys.argv[2])
    elif cmd == "season" and len(sys.argv) > 2:
        season(sys.argv[2], sys.argv[3:])
    elif cmd == "prepare":
        prepare()
    elif cmd == "check-next":
        sys.exit(check("next.json"))
    elif cmd == "check":
        sys.exit(check())
    elif cmd == "update":
        update()
    else:
        sys.exit(__doc__)

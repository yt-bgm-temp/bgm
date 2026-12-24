#!/usr/bin/env python3
"""過去に選んだ曲の台帳（library.json）を扱う。

  candidates DATE  その日に使える過去の曲を、使うべき順に表示する
  check            today.json を検査する（問題があれば終了コード 1）
  update           today.json の内容を library.json と history.json に記録する（同じ日は上書き）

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
GAP = 7          # 過去の曲は、前回から7日以上あける
NEW_GAP_KEEP = 30  # history.json に残す日数
NAMES = ["Lo-fi / Chill", "Jazz", "Instrumental", "Café Music & Acoustic", "Pop",
         "Movie & Anime Instrumentals", "Bossa Nova & Soft Soul"]
NEAR = {0: [1], 1: [6, 0], 2: [5], 3: [4, 6], 4: [3], 5: [2], 6: [1, 3]}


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


def candidates(date):
    lib = load("library.json", {"tracks": {}})["tracks"]
    ng, good = votes()
    wd = dt.date.fromisoformat(date).weekday()
    for rank, day in enumerate([wd] + NEAR[wd]):
        rows = []
        for i, e in lib.items():
            last = last_before(e, date)
            if i in ng or e["day"] != day or last is None or days(last, date) < GAP:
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


def check():
    errs, warns = [], []
    t = load("today.json", None)
    lib = load("library.json", {"tracks": {}})["tracks"]
    ng, good = votes()
    if set(t) != {"date", "theme", "tracks"}:
        errs.append("today.json のキーは date / theme / tracks だけにする")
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
        if x["id"] in ng:
            errs.append(f"{name}: 🚫が付いている")
        last = last_before(lib[x["id"]], t["date"]) if x["id"] in lib else None
        if last:
            past += 1
            liked += x["id"] in good
            if days(last, t["date"]) < GAP:
                errs.append(f"{name}: 前回（{last}）から{GAP}日たっていない")
    for a, n in collections.Counter(x["artist"] for x in t["tracks"]).items():
        if n > 3:
            errs.append(f"{a}: 同じアーティストが{n}曲（3曲まで）")
    if liked > GOOD_MAX:
        errs.append(f"過去の曲に👍の曲が{liked}曲ある（{GOOD_MAX}曲まで。超えた分は👍のない曲に替える）")
    print(f"{t['date']} {t['theme']}：全{len(ids)}曲（新しい曲 {len(ids) - past}、過去の曲 {past}、うち👍 {liked}）")
    if len(ids) < 40:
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
    elif cmd == "check":
        sys.exit(check())
    elif cmd == "update":
        update()
    else:
        sys.exit(__doc__)

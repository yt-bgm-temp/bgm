"""today.json（と翌日の候補 next.json）の各曲を YouTube Data API で確認し、日本で再生できない曲を外す。

外す条件:
  - 動画が見つからない（削除・非公開）
  - 公開状態が public でない / アップロード処理が終わっていない
  - 埋め込み不可（他のサイトでの再生が許可されていない）
  - 日本（JP）が地域制限で再生できない
API キーは環境変数 YT_API_KEY から読む。無ければ何もしない。
"""
import datetime
import json
import os
import sys
import urllib.parse
import urllib.request

REGION = "JP"
PATHS = ["today.json", "next.json"]  # next.json は、翌日の候補（先に聴いて確かめる用）


def fetch(ids, key):
    q = urllib.parse.urlencode({
        "part": "snippet,status,contentDetails,statistics",
        "id": ",".join(ids),
        "key": key,
    })
    with urllib.request.urlopen("https://www.googleapis.com/youtube/v3/videos?" + q, timeout=30) as r:
        return {item["id"]: item for item in json.load(r).get("items", [])}


def reason(item):
    if item is None:
        return "動画が見つからない（削除・非公開）"
    st = item.get("status", {})
    if st.get("privacyStatus") != "public":
        return "公開されていない"
    if st.get("uploadStatus") not in (None, "processed"):
        return "再生できる状態でない"
    if st.get("embeddable") is False:
        return "埋め込み不可"
    rr = item.get("contentDetails", {}).get("regionRestriction", {})
    if REGION in rr.get("blocked", []):
        return "日本で再生不可"
    if "allowed" in rr and REGION not in rr["allowed"]:
        return "日本で再生不可"
    return None


def main():
    key = os.environ.get("YT_API_KEY", "").strip()
    if not key:
        print("YT_API_KEY が未設定のため、確認をスキップします。")
        return 0
    today = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=9))).date().isoformat()
    notes = []
    for path in PATHS:
        if not os.path.exists(path):
            continue
        data = json.load(open(path, encoding="utf-8"))
        if path != "today.json" and data.get("date", "") <= today:
            continue  # 使い終わった候補は調べない
        print(f"== {path}")
        s = clean(path, data, key)
        if s:
            notes.append(s)
    with open(os.environ.get("GITHUB_OUTPUT", os.devnull), "a", encoding="utf-8") as out:
        out.write(f"summary={'; '.join(notes)}\n")
    return 0


def clean(PATH, data, key):
    tracks = data.get("tracks", [])
    ids = [t["id"] for t in tracks]
    info = {}
    for i in range(0, len(ids), 50):
        info.update(fetch(ids[i:i + 50], key))

    keep, removed = [], []
    for t in tracks:
        r = reason(info.get(t["id"]))
        views = info.get(t["id"], {}).get("statistics", {}).get("viewCount", "?")
        item = info.get(t["id"], {})
        channel = item.get("snippet", {}).get("channelTitle", "?")
        length = item.get("contentDetails", {}).get("duration", "?")
        print(f"{t['id']}  {t['title']} / {t['artist']}  再生数={views}  チャンネル={channel}  長さ={length}  -> {r or 'OK'}")
        (removed if r else keep).append((t, r))

    if not removed:
        print("すべて再生可能でした。")
        return ""
    if not keep:
        print("全曲が再生不可と判定されたため、念のため変更しません。")
        return ""

    data["tracks"] = [t for t, _ in keep]
    with open(PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")
    summary = "; ".join(f"{t['title']} / {t['artist']}（{r}）" for t, r in removed)
    print("外した曲: " + summary)
    return summary


if __name__ == "__main__":
    sys.exit(main())

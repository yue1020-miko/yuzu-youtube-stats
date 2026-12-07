"""YouTube Data API で公開データを取って data.json を更新する。

環境変数 YT_API_KEY に API キーを入れて実行する（GitHub Actions では Secrets から渡す）。
data.json には、チャンネルの数字・全動画の数字・毎日のスナップショット（history）が入る。
"""
import json
import os
import re
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

CHANNEL_ID = "UC_VGXxg7MowKF-E8seHiHDA"
API = "https://www.googleapis.com/youtube/v3/"
JST = timezone(timedelta(hours=9))
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data.json")
KEEP_DAYS = 400  # history は約1年分残す


def api(path, **params):
    params["key"] = os.environ["YT_API_KEY"]
    url = API + path + "?" + urllib.parse.urlencode(params)
    with urllib.request.urlopen(url, timeout=30) as r:
        return json.load(r)


def seconds(iso):
    m = re.fullmatch(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", iso or "")
    if not m:
        return 0
    d, h, mi, s = (int(x or 0) for x in m.groups())
    return ((d * 24 + h) * 60 + mi) * 60 + s


def is_short(video_id, sec):
    """/shorts/ID が開ければショート。確認できないときは長さで判定する。"""
    req = urllib.request.Request(
        f"https://www.youtube.com/shorts/{video_id}",
        method="HEAD",
        headers={"User-Agent": "Mozilla/5.0"},
    )

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k):
            return None

    try:
        r = urllib.request.build_opener(NoRedirect).open(req, timeout=15)
        return r.status == 200
    except urllib.error.HTTPError as e:
        if e.code in (301, 302, 303, 307, 308):
            return False
    except Exception:
        pass
    return sec <= 90


def song_name(title):
    return re.split(r"\s*(?:/|／|#|\[|［|\(|（)", title)[0].strip() or title


def main():
    old = {}
    if os.path.exists(DATA):
        with open(DATA, encoding="utf-8") as f:
            old = json.load(f)
    known_kind = {v["id"]: v["kind"] for v in old.get("videos", [])}

    ch = api("channels", part="snippet,statistics,contentDetails", id=CHANNEL_ID)["items"][0]
    uploads = ch["contentDetails"]["relatedPlaylists"]["uploads"]

    ids, token = [], None
    while True:
        p = dict(part="contentDetails", playlistId=uploads, maxResults=50)
        if token:
            p["pageToken"] = token
        res = api("playlistItems", **p)
        ids += [i["contentDetails"]["videoId"] for i in res["items"]]
        token = res.get("nextPageToken")
        if not token:
            break

    videos = []
    for i in range(0, len(ids), 50):
        res = api("videos", part="snippet,statistics,contentDetails", id=",".join(ids[i : i + 50]))
        for v in res["items"]:
            sn, st = v["snippet"], v["statistics"]
            sec = seconds(v["contentDetails"]["duration"])
            if v["id"] in known_kind and known_kind[v["id"]] != "L":
                short = True
            elif v["id"] in known_kind:
                short = False
            else:
                short = is_short(v["id"], sec)
            kind = ("A" if "アカペラ" in sn["title"] else "S") if short else "L"
            pub = datetime.fromisoformat(sn["publishedAt"].replace("Z", "+00:00")).astimezone(JST)
            videos.append(
                dict(
                    id=v["id"],
                    date=pub.strftime("%Y-%m-%d"),
                    title=sn["title"],
                    song=song_name(sn["title"]),
                    kind=kind,
                    sec=sec,
                    views=int(st.get("viewCount", 0)),
                    likes=int(st.get("likeCount", 0)),
                    comments=int(st.get("commentCount", 0)),
                )
            )
    videos.sort(key=lambda v: v["date"])

    now = datetime.now(JST)
    today = now.strftime("%Y-%m-%d")
    stats = ch["statistics"]
    channel = dict(
        title=ch["snippet"]["title"],
        subs=int(stats.get("subscriberCount", 0)),
        views=int(stats.get("viewCount", 0)),
        count=len(videos),
    )
    snap = dict(
        date=today,
        subs=channel["subs"],
        views=sum(v["views"] for v in videos),
        v={v["id"]: v["views"] for v in videos},
    )
    history = [h for h in old.get("history", []) if h["date"] != today] + [snap]
    history.sort(key=lambda h: h["date"])
    cutoff = (now - timedelta(days=KEEP_DAYS)).strftime("%Y-%m-%d")
    history = [h for h in history if h["date"] >= cutoff]

    out = dict(updated=now.strftime("%Y-%m-%d %H:%M"), channel=channel, videos=videos, history=history)
    with open(DATA, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, separators=(",", ":"))
    print(f"ok: {len(videos)} videos, subs {channel['subs']}, history {len(history)} days")


if __name__ == "__main__":
    if not os.environ.get("YT_API_KEY"):
        sys.exit("YT_API_KEY がありません")
    main()

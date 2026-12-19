"""Self-learning posting times and daily video count.

Starts from published research for Indian audiences (priors below), then learns from this channel's OWN results:
every published post gets a score 24-72 h later (views relative to the channel median) and the hour's score is updated.
Times are chosen per platform (YouTube, Instagram and Facebook can each get a different hour), with ~20% exploration
so new hours keep being tested. Daily count rises when results improve and drops when extra videos only dilute views.
"""
import random
import statistics

# Research priors (IST hour -> relative strength 0..1). Sources summarised in README:
# India evening prime time ~19:00-23:00; Shorts also 07:00-09:00; IG India ~19:30-21:30; FB Reels India 20:00-22:00 weekdays,
# 12:00-14:00 weekends. Studies disagree, so these are only starting points - own data overrides them quickly.
PRIORS = {
    "youtube":   {7: .70, 8: .72, 9: .55, 12: .55, 13: .60, 14: .58, 16: .62, 17: .70, 18: .72, 19: .82, 20: .90, 21: .90, 22: .82, 23: .70},
    "instagram": {7: .55, 8: .58, 9: .50, 12: .52, 13: .55, 14: .55, 17: .60, 18: .66, 19: .82, 20: .90, 21: .86, 22: .74},
    "facebook":  {8: .60, 9: .62, 12: .60, 13: .64, 14: .60, 16: .58, 17: .62, 19: .72, 20: .86, 21: .84, 22: .70},
}
WEEKEND_BONUS = {"facebook": {12: .15, 13: .15, 14: .10}, "instagram": {21: .05, 22: .05}}
PRIOR_WEIGHT = 3.0          # how many real posts a prior is worth
EXPLORE = 0.2
MIN_GAP_H = 2


def _scores(state, platform, weekend):
    perf = state.get("timing", {}).get(platform, {})
    out = {}
    for h, p in PRIORS[platform].items():
        prior = p + (WEEKEND_BONUS.get(platform, {}).get(h, 0) if weekend else 0)
        obs = perf.get(str(h), [])
        out[h] = (prior * PRIOR_WEIGHT + sum(obs)) / (PRIOR_WEIGHT + len(obs))
    return out


def choose_hours(state, platform, n, weekend=False, taken=(), earliest=0):
    """n distinct hours (>= earliest), at least MIN_GAP_H apart, best-scoring with some exploration. Returned sorted."""
    sc = _scores(state, platform, weekend)
    ranked = [h for h in sorted(sc, key=sc.get, reverse=True) if h >= earliest] or [max(sc)]
    picked = []
    pool = list(ranked)
    while pool and len(picked) < n:
        if random.random() < EXPLORE and len(pool) > 1:
            h = random.choice(pool[1:])                     # test a less-proven hour
        else:
            h = pool[0]
        pool.remove(h)
        if all(abs(h - x) >= MIN_GAP_H for x in list(picked) + list(taken)):
            picked.append(h)
    if len(picked) < n:                                     # not enough gaps: fill with any remaining hours
        for h in ranked:
            if h not in picked and len(picked) < n:
                picked.append(h)
    return sorted(picked)


def record(state, platform, hour, views, channel_views):
    """Score a finished post: views relative to the channel median, squashed to 0..1 so outliers do not dominate."""
    med = statistics.median(channel_views) if channel_views else max(views, 1)
    rel = views / max(med, 1)
    score = rel / (1 + rel)                                  # 1x median -> 0.5, 3x -> 0.75
    t = state.setdefault("timing", {}).setdefault(platform, {})
    lst = t.setdefault(str(hour), [])
    lst.append(round(score, 3))
    t[str(hour)] = lst[-30:]


def daily_count(state, channel):
    """Adaptive number of videos per day within [min, max]."""
    lo, hi = int(channel.get("videos_min", 2)), int(channel.get("videos_max", 6))
    key = "daily_count_" + channel.get("key", "")
    cur = int(state.get(key, channel.get("videos_start", 4)))
    hist = state.get("daily_views", [])                      # [{"date":..,"videos":n,"views":v}] filled by analytics
    if len(hist) >= 14:
        last, prev = hist[-7:], hist[-14:-7]
        per_last = sum(d["views"] for d in last) / max(1, sum(d["videos"] for d in last))
        per_prev = sum(d["views"] for d in prev) / max(1, sum(d["videos"] for d in prev))
        tot_last, tot_prev = sum(d["views"] for d in last), sum(d["views"] for d in prev)
        if tot_last > tot_prev * 1.1 and per_last >= per_prev * 0.85:
            cur += 1                                          # more videos are paying off
        elif per_last < per_prev * 0.6:
            cur -= 1                                          # extra videos only dilute views
    cur = max(lo, min(hi, cur))
    state[key] = cur
    return cur

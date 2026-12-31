import glob
import hashlib
import json
import os
import subprocess
import sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone

TZ_OFFSET = timezone(timedelta(hours=8))
ANTIGRAVITY_DIR = r"C:\Users\Administrator\.gemini\antigravity"
BRAIN_DIR = os.path.join(ANTIGRAVITY_DIR, "brain")
REPO_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_OUT = os.path.join(REPO_DIR, "data", "usage_data.json")


def parse_ts(ts_str):
    if not ts_str:
        return None
    try:
        s = ts_str.rstrip("Z")
        if "." in s:
            base, frac = s.split(".", 1)
            frac = (frac + "000000")[:6]
            s = f"{base}.{frac}"
            dt = datetime.strptime(s, "%Y-%m-%dT%H:%M:%S.%f")
        else:
            dt = datetime.strptime(s, "%Y-%m-%dT%H:%M:%S")
        return dt.replace(tzinfo=timezone.utc).astimezone(TZ_OFFSET)
    except Exception:
        return None


def pretty_model_name(raw):
    if not raw:
        return "Unknown"
    mapping = {
        "gemini-4-hydrogen-tiered-high": "Gemini Hydrogen (High)",
        "gemini-4-hydrogen-tiered-xhigh": "Gemini Hydrogen (XHigh)",
        "gemini-4-hydrogen-tiered-medium": "Gemini Hydrogen (Medium)",
        "gemini-4-hydrogen-medium": "Gemini Hydrogen (Medium)",
        "gemini-4-hydrogen-tiered-low": "Gemini Hydrogen (Low)",
        "gemini-4-hydrogen-low": "Gemini Hydrogen (Low)",
        "gemini-4-neon-tiered-high": "Gemini Neon (High)",
        "gemini-4-neon-high": "Gemini Neon (High)",
        "gemini-4-neon-tiered-xhigh": "Gemini Neon (XHigh)",
        "gemini-4-neon-tiered-medium": "Gemini Neon (Medium)",
        "gemini-4-neon-medium": "Gemini Neon (Medium)",
        "gemini-4-neon-tiered-low": "Gemini Neon (Low)",
        "gemini-4-carbon-tiered-high": "Gemini Carbon (High)",
        "gemini-4-carbon-tiered-medium": "Gemini Carbon (Medium)",
        "gemini-4-carbon-medium": "Gemini Carbon (Medium)",
        "gemini-4-carbon-tiered-low": "Gemini Carbon (Low)",
        "gemini-4-helium-tiered-high": "Gemini Helium (High)",
        "gemini-4-helium-tiered-xhigh": "Gemini Helium (XHigh)",
        "gemini-4-helium-tiered-medium": "Gemini Helium (Medium)",
        "gemini-4-helium-medium": "Gemini Helium (Medium)",
        "gemini-helium-medium": "Gemini Helium (Medium)",
        "gemini-4-helium-tiered-low": "Gemini Helium (Low)",
    }
    return mapping.get(raw, raw)


def classify_conversation(first_prompt, user_turns, has_annotation_file):
    t = (first_prompt or "").lower()
    if "jarvis slack" in t or "twice-daily check-in" in t or "slack workspace" in t:
        return "Automation (Slack)"
    if "garmin" in t or "run sync" in t or "vo2 max" in t:
        return "Automation (Garmin)"
    if user_turns == 0 or not has_annotation_file:
        return "Subagent / Background"
    return "Interactive"


def short_anon_id(conv_id):
    return "s-" + hashlib.sha256(conv_id.encode("utf-8")).hexdigest()[:8]


def collect_usage():
    transcript_files = glob.glob(
        os.path.join(BRAIN_DIR, "*", ".system_generated", "logs", "transcript.jsonl")
    )
    annotations_dir = os.path.join(ANTIGRAVITY_DIR, "annotations")
    annotation_ids = set()
    if os.path.isdir(annotations_dir):
        for fn in os.listdir(annotations_dir):
            if fn.endswith(".pbtxt"):
                annotation_ids.add(fn[:-6])

    conversations = []
    daily_stats = defaultdict(
        lambda: {
            "date": "",
            "conversations": 0,
            "user_turns": 0,
            "model_calls": 0,
            "tool_calls": 0,
            "input_tokens": 0,
            "cache_read_tokens": 0,
            "output_tokens": 0,
            "errors": 0,
        }
    )
    hourly_heatmap = [[0 for _ in range(24)] for _ in range(7)]
    model_stats = defaultdict(
        lambda: {
            "name": "",
            "calls": 0,
            "input_tokens": 0,
            "cache_read_tokens": 0,
            "output_tokens": 0,
            "tool_calls": 0,
        }
    )
    tool_stats = Counter()
    category_stats = defaultdict(
        lambda: {
            "conversations": 0,
            "model_calls": 0,
            "tool_calls": 0,
            "input_tokens": 0,
            "cache_read_tokens": 0,
            "output_tokens": 0,
        }
    )

    totals = {
        "conversations_total": 0,
        "user_turns": 0,
        "model_calls": 0,
        "tool_calls": 0,
        "input_tokens": 0,
        "cache_read_tokens": 0,
        "output_tokens": 0,
        "total_prompt_tokens": 0,
        "total_tokens": 0,
        "overall_cache_hit_pct": 0.0,
        "command_errors": 0,
        "subagent_invocations": 0,
        "artifacts_created": 0,
        "disk_bytes_brain": 0,
    }

    for tf in transcript_files:
        conv_dir = os.path.dirname(os.path.dirname(os.path.dirname(tf)))
        conv_id = os.path.basename(conv_dir)

        conv_input = 0
        conv_cache = 0
        conv_output = 0
        conv_model_calls = 0
        conv_user_turns = 0
        conv_tool_calls = 0
        conv_errors = 0
        conv_models = Counter()
        conv_tools = Counter()
        first_ts = None
        last_ts = None
        first_prompt = ""

        artifacts_count = 0
        media_count = 0
        conv_bytes = 0
        for root, dirs, files in os.walk(conv_dir):
            for fn in files:
                fp = os.path.join(root, fn)
                try:
                    conv_bytes += os.path.getsize(fp)
                except OSError:
                    pass
                if ".system_generated" not in root and "scratch" not in root:
                    if ".resolved" in fn or fn.endswith(".metadata.json"):
                        continue
                    ext = os.path.splitext(fn)[1].lower()
                    if ext in (".png", ".jpg", ".jpeg", ".webp", ".gif", ".mp4", ".webm"):
                        media_count += 1
                    else:
                        artifacts_count += 1

        totals["disk_bytes_brain"] += conv_bytes
        totals["artifacts_created"] += artifacts_count

        with open(tf, "r", encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    step = json.loads(line)
                except json.JSONDecodeError:
                    continue

                stype = step.get("type", "UNKNOWN")
                dt = parse_ts(step.get("created_at"))
                if dt:
                    if first_ts is None or dt < first_ts:
                        first_ts = dt
                    if last_ts is None or dt > last_ts:
                        last_ts = dt
                    day_key = dt.strftime("%Y-%m-%d")
                else:
                    day_key = None

                if stype == "USER_INPUT":
                    conv_user_turns += 1
                    totals["user_turns"] += 1
                    if not first_prompt:
                        c = step.get("content", "")
                        if "<USER_REQUEST>" in c:
                            c = c.split("<USER_REQUEST>", 1)[1]
                            if "</USER_REQUEST>" in c:
                                c = c.split("</USER_REQUEST>", 1)[0]
                        first_prompt = " ".join(c.strip().split())[:300]
                    if dt:
                        daily_stats[day_key]["date"] = day_key
                        daily_stats[day_key]["user_turns"] += 1
                        hourly_heatmap[dt.weekday()][dt.hour] += 1

                if stype == "PLANNER_RESPONSE" or "input_tokens" in step or "output_tokens" in step:
                    inp = int(step.get("input_tokens") or 0)
                    cache = int(step.get("cache_read_tokens") or 0)
                    out = int(step.get("output_tokens") or 0)
                    raw_model = step.get("model") or ""
                    if raw_model or inp or out:
                        conv_model_calls += 1
                        conv_input += inp
                        conv_cache += cache
                        conv_output += out
                        totals["model_calls"] += 1
                        totals["input_tokens"] += inp
                        totals["cache_read_tokens"] += cache
                        totals["output_tokens"] += out
                        if raw_model:
                            mname = pretty_model_name(raw_model)
                            conv_models[mname] += 1
                            ms = model_stats[mname]
                            ms["name"] = mname
                            ms["calls"] += 1
                            ms["input_tokens"] += inp
                            ms["cache_read_tokens"] += cache
                            ms["output_tokens"] += out
                        if dt:
                            daily_stats[day_key]["date"] = day_key
                            daily_stats[day_key]["model_calls"] += 1
                            daily_stats[day_key]["input_tokens"] += inp
                            daily_stats[day_key]["cache_read_tokens"] += cache
                            daily_stats[day_key]["output_tokens"] += out
                            hourly_heatmap[dt.weekday()][dt.hour] += 1

                tcs = step.get("tool_calls") or []
                if tcs:
                    raw_model = step.get("model") or ""
                    for tc in tcs:
                        tname = tc.get("name", "unknown")
                        conv_tool_calls += 1
                        conv_tools[tname] += 1
                        tool_stats[tname] += 1
                        totals["tool_calls"] += 1
                        if tname == "invoke_subagent":
                            totals["subagent_invocations"] += 1
                        if raw_model:
                            model_stats[pretty_model_name(raw_model)]["tool_calls"] += 1
                    if dt:
                        daily_stats[day_key]["date"] = day_key
                        daily_stats[day_key]["tool_calls"] += len(tcs)

                exit_code = step.get("exit_code")
                if exit_code is not None and exit_code != 0:
                    conv_errors += 1
                    totals["command_errors"] += 1
                    if dt:
                        daily_stats[day_key]["date"] = day_key
                        daily_stats[day_key]["errors"] += 1

        category = classify_conversation(
            first_prompt, conv_user_turns, conv_id in annotation_ids
        )
        duration_sec = (
            int((last_ts - first_ts).total_seconds())
            if (first_ts and last_ts and last_ts >= first_ts)
            else 0
        )

        if first_ts:
            dk = first_ts.strftime("%Y-%m-%d")
            daily_stats[dk]["date"] = dk
            daily_stats[dk]["conversations"] += 1

        cs = category_stats[category]
        cs["conversations"] += 1
        cs["model_calls"] += conv_model_calls
        cs["tool_calls"] += conv_tool_calls
        cs["input_tokens"] += conv_input
        cs["cache_read_tokens"] += conv_cache
        cs["output_tokens"] += conv_output

        primary_model = conv_models.most_common(1)[0][0] if conv_models else "Unknown"
        total_prompt = conv_input + conv_cache
        cache_hit_pct = (
            round(100.0 * conv_cache / total_prompt, 1) if total_prompt > 0 else 0.0
        )

        conversations.append(
            {
                "id": short_anon_id(conv_id),
                "category": category,
                "primary_model": primary_model,
                "date": first_ts.strftime("%Y-%m-%d") if first_ts else "",
                "created_at": first_ts.isoformat() if first_ts else "",
                "updated_at": last_ts.isoformat() if last_ts else "",
                "duration_sec": duration_sec,
                "user_turns": conv_user_turns,
                "model_calls": conv_model_calls,
                "tool_calls": conv_tool_calls,
                "input_tokens": conv_input,
                "cache_read_tokens": conv_cache,
                "output_tokens": conv_output,
                "total_tokens": conv_input + conv_cache + conv_output,
                "cache_hit_pct": cache_hit_pct,
                "errors": conv_errors,
                "artifacts": artifacts_count,
                "media": media_count,
                "disk_bytes": conv_bytes,
                "top_tools": conv_tools.most_common(4),
            }
        )

    # Sort chronologically first to assign stable anonymized sequence numbers per category
    conversations.sort(key=lambda x: x["created_at"])
    cat_counters = Counter()
    prefix_map = {
        "Interactive": "Interactive Session",
        "Automation (Slack)": "Slack Check-In",
        "Automation (Garmin)": "Garmin Run Sync",
        "Subagent / Background": "Subagent Task",
    }
    for c in conversations:
        cat_counters[c["category"]] += 1
        label = prefix_map.get(c["category"], c["category"])
        c["title"] = f"{label} #{cat_counters[c['category']]:02d}"

    conversations.sort(key=lambda x: x["updated_at"], reverse=True)

    totals["conversations_total"] = len(conversations)
    totals["total_prompt_tokens"] = totals["input_tokens"] + totals["cache_read_tokens"]
    totals["total_tokens"] = (
        totals["input_tokens"] + totals["cache_read_tokens"] + totals["output_tokens"]
    )
    totals["overall_cache_hit_pct"] = (
        round(100.0 * totals["cache_read_tokens"] / totals["total_prompt_tokens"], 1)
        if totals["total_prompt_tokens"] > 0
        else 0.0
    )

    daily_list = sorted(daily_stats.values(), key=lambda x: x["date"])
    model_list = sorted(
        model_stats.values(),
        key=lambda x: x["input_tokens"] + x["cache_read_tokens"] + x["output_tokens"],
        reverse=True,
    )
    tool_list = [{"name": k, "count": v} for k, v in tool_stats.most_common()]
    category_list = [
        {"category": k, **v}
        for k, v in sorted(
            category_stats.items(), key=lambda x: x[1]["conversations"], reverse=True
        )
    ]

    return {
        "generated_at": datetime.now(TZ_OFFSET).isoformat(),
        "timezone": "UTC+08:00",
        "anonymized": True,
        "totals": totals,
        "daily": daily_list,
        "hourly_heatmap": hourly_heatmap,
        "models": model_list,
        "tools": tool_list,
        "categories": category_list,
        "conversations": conversations,
    }


def git_push_if_changed():
    # Only commit if meaningful telemetry changed (ignore generated_at-only diffs)
    os.chdir(REPO_DIR)
    status = subprocess.run(
        ["git", "status", "--porcelain", "data/usage_data.json"],
        capture_output=True,
        text=True,
    )
    if not status.stdout.strip():
        print("No changes to commit.")
        return

    subprocess.run(["git", "add", "data/usage_data.json"], check=True)
    ts = datetime.now(TZ_OFFSET).strftime("%Y-%m-%d %H:%M UTC+8")
    subprocess.run(
        ["git", "commit", "-m", f"chore: sync usage metrics ({ts})"],
        check=True,
    )
    subprocess.run(["git", "push", "origin", "main"], check=True)
    print(f"Pushed updated usage metrics at {ts}.")


def main():
    push = "--push" in sys.argv
    data = collect_usage()
    os.makedirs(os.path.dirname(DATA_OUT), exist_ok=True)

    # Check if only generated_at changed to avoid noisy hourly empty commits
    if os.path.exists(DATA_OUT):
        try:
            old = json.load(open(DATA_OUT, "r", encoding="utf-8"))
            old_cmp = {k: v for k, v in old.items() if k != "generated_at"}
            new_cmp = {k: v for k, v in data.items() if k != "generated_at"}
            if old_cmp == new_cmp:
                print("Telemetry unchanged since last sync; skipping write/push.")
                return
        except Exception:
            pass

    with open(DATA_OUT, "w", encoding="utf-8") as f:
        json.dump(data, f, separators=(",", ":"))
    print(
        f"Wrote {DATA_OUT} ({data['totals']['conversations_total']} sessions, {data['totals']['total_tokens']:,} tokens)."
    )

    if push:
        git_push_if_changed()


if __name__ == "__main__":
    main()

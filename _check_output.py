#!/usr/bin/env python3
"""Quick check: what's in the generated JSON and HTML reports?"""
import json
from pathlib import Path

reports_dir = Path("eval_reports")

# --- JSON ---
json_files = sorted(reports_dir.glob("*.json"))
if not json_files:
    print("No JSON files found!")
else:
    f = json_files[-1]  # latest
    print(f"=== JSON FILE: {f.name} ({f.stat().st_size:,} bytes) ===\n")
    data = json.loads(f.read_text())

    print("TOP-LEVEL KEYS:")
    for k in data:
        v = data[k]
        if isinstance(v, list):
            print(f"  {k}: list[{len(v)} items]")
        elif isinstance(v, dict):
            print(f"  {k}: dict with keys {list(v.keys())}")
        else:
            print(f"  {k}: {v}")

    print(f"\nSUMMARY:")
    s = data.get("summary", {})
    for k, v in s.items():
        print(f"  {k}: {v}")

    print(f"\nRESULTS ({len(data['results'])} cases):")
    for i, r in enumerate(data["results"]):
        print(f"\n  Case {i+1}: {r.get('name', r.get('eval_id'))}")
        print(f"    Keys present: {list(r.keys())}")
        print(f"    eval_id:       {r.get('eval_id')}")
        print(f"    passed:        {r.get('passed')}")
        print(f"    is_error:      {r.get('is_error')}")
        print(f"    error:         {r.get('error')}")
        resp = r.get("actual_response", "")
        print(f"    actual_response: {resp[:80]}{'...' if len(resp)>80 else ''}")
        tc = r.get("actual_tool_calls", [])
        print(f"    actual_tool_calls: {tc}")
        traj = r.get("trajectory", [])
        print(f"    trajectory: {traj if traj else '(empty)'}")
        msgs = r.get("messages", [])
        print(f"    messages: {len(msgs)} items" if msgs else "    messages: (empty)")
        print(f"    duration_seconds: {r.get('duration_seconds')}")
        crs = r.get("criterion_results", [])
        print(f"    criterion_results: {len(crs)} criteria")
        for j, cr in enumerate(crs):
            print(f"      [{j+1}] {cr['criterion']}: score={cr['score']}, "
                  f"threshold={cr['threshold']}, passed={cr['passed']}")
            if cr.get("reason"):
                print(f"          reason: {cr['reason'][:100]}...")
            if cr.get("details"):
                print(f"          details keys: {list(cr['details'].keys())}")
            if cr.get("error"):
                print(f"          error: {cr['error']}")

# --- HTML ---
print("\n" + "=" * 70)
html_files = sorted(reports_dir.glob("*.html"))
if not html_files:
    print("No HTML files found!")
else:
    f = html_files[-1]
    html = f.read_text()
    print(f"=== HTML FILE: {f.name} ({f.stat().st_size:,} bytes) ===\n")
    print(f"  Has <!DOCTYPE html>: {'<!DOCTYPE html>' in html}")
    print(f"  Has <title>:         {'<title>' in html}")
    print(f"  Has case-item divs:  {html.count('case-item')}")
    print(f"  Has criterion-item:  {html.count('criterion-item')}")
    print(f"  Has filter buttons:  {html.count('filter-btn')}")
    print(f"  Has pass/fail stats: {'pass_rate' in html or 'passed' in html.lower()}")

# --- JUnit XML ---
print("\n" + "=" * 70)
xml_files = sorted(reports_dir.glob("*junit*.xml"))
if not xml_files:
    print("No JUnit XML files found!")
else:
    f = xml_files[-1]
    xml = f.read_text()
    print(f"=== JUNIT XML FILE: {f.name} ({f.stat().st_size:,} bytes) ===\n")
    print(f"  Has <testsuite>:  {'testsuite' in xml}")
    print(f"  Has <testcase>:   {xml.count('<testcase')}")
    print(f"  Has <failure>:    {xml.count('<failure')}")
    print(f"  First 500 chars:\n{xml[:500]}")

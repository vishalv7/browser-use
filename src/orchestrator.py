import json
import os
import time
from typing import Dict, Any, Optional, List
import logging
from playwright.sync_api import Page
from openai import OpenAI
import atk


def get_openai_client() -> OpenAI:
    api_key = os.getenv('OPENAI_API_KEY')
    return OpenAI(api_key=api_key)


SYSTEM_PROMPT = (
    "You are a web automation planner. Propose exactly ONE action from the Action Toolkit "
    "in STRICT JSON only (no code fences, no markdown, no prose), with keys: action, args, reason. "
    "Prefer Playwright-native targeting: get_by_role, get_by_label, get_by_placeholder, text; avoid CSS unless necessary. "
    "NEVER open new tabs. Always remain in the same tab.\n\n"
    "OVERLAY/TAB STRATEGY: If you see overlayInfo.hasOverlays=true or overlayInfo.overlayTriggers, "
    "and your target element isn't visible/clickable, first click on overlay triggers (tabs, menus) "
    "to reveal hidden content. Look for elements with classes like 'tabs', 'overlay-sections', "
    "or text like 'Schedule' that might activate the Track & Trace section."
)


logger = logging.getLogger(__name__)


def step_plan(client: OpenAI, goal: str, snapshot: Dict[str, Any], last_result: Dict[str, Any]) -> Dict[str, Any]:
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": json.dumps({
            "goal": goal,
            "page": snapshot,
            "last_result": last_result
        })}
    ]
    logger.info(f"orchestrator.step_plan.request: goal={goal}")
    resp = client.chat.completions.create(
        model=os.getenv("OPENAI_MODEL", "gpt-4o"),
        messages=messages,
        temperature=0,
        max_tokens=300,
    )
    content = resp.choices[0].message.content.strip()
    try:
        logger.info(f"orchestrator.step_plan.response: {content[:500]}")
    except Exception:
        pass
    return json.loads(content)


def execute_action(page: Page, plan: Dict[str, Any], booking_id: str) -> Dict[str, Any]:
    action = plan.get('action')
    args = plan.get('args', {})
    # Coercions for reliability
    if action == 'fill' and 'text' not in args:
        args['text'] = booking_id
    if action == 'click' and args.get('by') == 'role' and ':' in args.get('value',''):
        # keep format role:name
        pass

    logger.info(f"orchestrator.execute: action={action} args={args}")
    if action == 'goto':
        return atk.goto(page, args.get('url'), args.get('wait_state', 'domcontentloaded'))
    if action == 'query_page':
        return {"success": True, "page": atk.query_page(page)}
    if action == 'click':
        return atk.click(page, args.get('by','text'), args.get('value',''))
    if action == 'fill':
        return atk.fill(page, args.get('by','placeholder'), args.get('value',''), args.get('text',''))
    if action == 'wait':
        return atk.wait(page, args.get('state','domcontentloaded'), args.get('ms'))
    if action == 'assert':
        return atk.assert_check(page, args.get('type','url_contains'), args.get('value',''))
    res = {"success": False, "error": f"unknown action {action}"}
    logger.info(f"orchestrator.execute.result: {res}")
    return res


def run_orchestration(page: Page, booking_id: str, start_url: str) -> Dict[str, Any]:
    client = get_openai_client()
    goal = (
        f"Open {start_url}, click HMM button and then on the page that opens, click Track & Trace, enter booking id {booking_id}, "
        f"click Search, and then extract vessel+voyage and arrival date. Always stay in the same tab."
    )
    # Warm up
    logger.info("orchestrator.start")
    atk.goto(page, start_url)
    last = {"success": True}
    for step in range(20):
        snap = atk.query_page(page)
        plan = step_plan(client, goal, snap, last)
        res = execute_action(page, plan, booking_id)
        last = res
        try:
            logger.info(f"orchestrator.step[{step}]: url='{page.url}' result={res}")
        except Exception:
            pass
        if not res.get('success'):
            # brief retry by continuing loop; LLM will replan
            continue
        # quick success heuristic: if URL contains hmm and 'track' or 'service', and booking id typed, next will be search
        if 'page' in res:
            # noop
            pass
        # Stop criteria will be enforced by caller after extraction
    logger.info("orchestrator.end")
    return {"success": True}



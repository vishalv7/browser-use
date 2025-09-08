from typing import Dict, Any, Optional
from playwright.sync_api import Page
import logging

logger = logging.getLogger(__name__)


def normalize_anchor_to_same_tab(page: Page, selector: str) -> None:
    """Legacy selector-based same-tab normalizer (kept for completeness)."""
    try:
        page.eval_on_selector(
            selector,
            "el => { if (el && el.tagName === 'A') el.setAttribute('target','_self'); }",
        )
    except Exception:
        pass


def _force_same_tab(page: Page, locator) -> None:
    """Ensure anchor clicks stay in current tab by setting target=_self."""
    try:
        locator.first.evaluate(
            "el => { const a = el.tagName==='A' ? el : el.closest('a'); if (a) a.setAttribute('target','_self'); }"
        )
    except Exception:
        # Best effort
        try:
            first_selector = locator.first.selector
            if first_selector:
                normalize_anchor_to_same_tab(page, first_selector)
        except Exception:
            pass


def _nearest_anchor_href(locator) -> Optional[str]:
    """Extract a navigable href from the element or nearest anchor, if any."""
    try:
        href = locator.first.evaluate(
            "el => { const a = el.tagName==='A' ? el : el.closest('a'); return a && a.href ? a.href : (el.href || null); }"
        )
        return href if isinstance(href, str) else None
    except Exception:
        return None


def resolve_locator(page: Page, by: str, value: str):
    if by == 'role':
        # value example: "button:Search"
        if ':' in value:
            role, name = value.split(':', 1)
            return page.get_by_role(role.strip(), name=name.strip())
        return page.get_by_role(value.strip())
    if by == 'label':
        return page.get_by_label(value, exact=False)
    if by == 'placeholder':
        return page.get_by_placeholder(value, exact=False)
    if by == 'text':
        return page.get_by_text(value, exact=False)
    if by == 'href':
        return page.locator(f"a[href*='{value}']")
    # default to css
    return page.locator(value)


def goto(page: Page, url: str, wait_state: str = 'domcontentloaded') -> Dict[str, Any]:
    try:
        before = page.url
    except Exception:
        before = ''
    logger.info(f"atk.goto: wait={wait_state} from='{before}' -> '{url}'")
    page.goto(url, wait_until=wait_state)
    logger.info(f"atk.goto: now url='{page.url}'")
    return {"success": True, "url": page.url}


def query_page(page: Page) -> Dict[str, Any]:
    try:
        page.wait_for_load_state('domcontentloaded', timeout=15000)
    except Exception:
        pass
    data = page.evaluate(
        """
        () => {
          const els = [];
          const sels = [
            'a','button','[role="button"]','[role="tab"]','input','textarea'
          ];
          sels.forEach(s => {
            document.querySelectorAll(s).forEach(el => {
              const r = el.getBoundingClientRect();
              if (r.width > 0 && r.height > 0) {
                els.push({
                  tag: el.tagName,
                  role: el.getAttribute('role') || '',
                  text: (el.innerText || el.textContent || '').trim(),
                  placeholder: el.getAttribute('placeholder') || '',
                  name: el.getAttribute('name') || '',
                  ariaLabel: el.getAttribute('aria-label') || '',
                  id: el.id || '',
                  href: el.href || ''
                });
              }
            });
          });
          const iframes = Array.from(document.querySelectorAll('iframe')).map(f => ({
            id: f.id || '', name: f.name || '', src: f.src || ''
          }));
          return { url: location.href, title: document.title, elements: els.slice(0,80), iframes };
        }
        """
    )
    try:
        logger.info(f"atk.query_page: url='{data.get('url','')}', elements={len(data.get('elements',[]))}, iframes={len(data.get('iframes',[]))}")
    except Exception:
        pass
    return data


def click(page: Page, by: str, value: str) -> Dict[str, Any]:
    locator = resolve_locator(page, by, value)
    try:
        # Enforce same-tab clicks for anchors
        _force_same_tab(page, locator)
        before = page.url
        count = 0
        try:
            count = locator.count()
        except Exception:
            pass
        logger.info(f"atk.click: by='{by}' value='{value}' candidates={count} url_before='{before}'")
        # Prefer goto via href for deterministic same-tab navigation
        href = _nearest_anchor_href(locator)
        if href and href.startswith('http'):
            logger.info(f"atk.click: goto via href='{href}'")
            page.goto(href, wait_until='domcontentloaded')
        else:
            locator.first.click()
        logger.info(f"atk.click: url_after='{page.url}'")
        return {"success": True, "url": page.url}
    except Exception as e:
        logger.warning(f"atk.click failed: {e}")
        return {"success": False, "error": str(e)}


def fill(page: Page, by: str, value: str, text: str) -> Dict[str, Any]:
    locator = resolve_locator(page, by, value)
    try:
        logger.info(f"atk.fill: by='{by}' value='{value}' len(text)={len(text)}")
        locator.first.fill(text)
        return {"success": True}
    except Exception:
        try:
            locator.first.click()
            page.keyboard.type(text)
            return {"success": True}
        except Exception as e:
            logger.warning(f"atk.fill failed: {e}")
            return {"success": False, "error": str(e)}


def wait(page: Page, state: str = 'domcontentloaded', ms: Optional[int] = None) -> Dict[str, Any]:
    try:
        page.wait_for_load_state(state, timeout=15000)
    except Exception:
        pass
    if ms:
        page.wait_for_timeout(ms)
    logger.info(f"atk.wait: state='{state}' ms={ms}")
    return {"success": True}


def assert_check(page: Page, type_: str, value: str) -> Dict[str, Any]:
    if type_ == 'url_contains':
        ok = value.lower() in (page.url or '').lower()
        logger.info(f"atk.assert: url_contains '{value}' -> {ok} (url='{page.url}')")
        return {"success": ok, "url": page.url}
    if type_ == 'text_visible':
        try:
            visible = page.get_by_text(value, exact=False).first.is_visible()
        except Exception:
            visible = False
        logger.info(f"atk.assert: text_visible '{value}' -> {visible}")
        return {"success": visible}
    return {"success": False, "error": f"unknown assert type {type_}"}



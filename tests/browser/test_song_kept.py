"""A section's menu stays the page's own through an edit that left it alone.

Proves: a song edit sends no menu it did not change, the menu on the page is
then the same element and still works, and a stub that meets another menu
than the one it stands for gets the page again. Does not prove what any of
it sounds like.
"""

from __future__ import annotations

SIZES = """() => { window.__sent = []; document.addEventListener("htmx:before:swap",
  (e) => __sent.push(e.detail.ctx.text || "")); }"""


def _song(studio):
    page = studio.open("song")
    page.evaluate(
        "() => htmx.ajax('POST', '/song/start',"
        " {values: {style: 'trance', seed: '1'}, swap: 'none'})"
    )
    page.wait_for_selector(".arr-section")
    studio.quiet()
    return page


def test_an_edit_keeps_the_menus_it_left_alone(studio, server):
    page = _song(studio)
    ids = page.locator(".arr-section").evaluate_all(
        "(a) => a.map((e) => e.id.slice(4))"
    )
    one, other = ids[1], ids[2]
    page.evaluate(SIZES)
    page.evaluate(
        "(id) => { document.getElementById(id).mine = 1; }", f"secmenu-{other}"
    )
    page.click(f'[popovertarget="secmenu-{one}"]')
    page.locator(f"#secmenu-{one} [aria-label='more repeats']").click()
    studio.quiet()
    sent = page.evaluate("() => __sent.join('')")
    assert f'id="secmenu-{other}" data-kept=' in sent and "data-stub" in sent
    assert page.evaluate("(id) => document.getElementById(id).mine", f"secmenu-{other}")
    assert page.locator("[data-stub]").count() == 0
    # the kept menu still does what it says, twice over
    page.keyboard.press("Escape")
    for _ in range(2):
        was = int(page.get_attribute(f"#sec-{other}", "data-repeats"))
        page.click(f'[popovertarget="secmenu-{other}"]')
        page.locator(f"#secmenu-{other} [aria-label='more repeats']").click()
        page.wait_for_selector(f'#sec-{other}[data-repeats="{was + 1}"]')
        studio.quiet()
        page.keyboard.press("Escape")
    assert studio.unexplained() == []


def test_a_stub_for_a_menu_the_page_lacks_brings_the_page_again(studio, server):
    page = _song(studio)
    ids = page.locator(".arr-section").evaluate_all(
        "(a) => a.map((e) => e.id.slice(4))"
    )
    # the page's menu changes while the answer is on its way
    page.evaluate(
        """(id) => document.addEventListener("htmx:before:swap", () => {
          document.getElementById(id).dataset.kept = "another";
        }, { once: true, capture: true })""",
        f"secmenu-{ids[2]}",
    )
    page.click(f'[popovertarget="secmenu-{ids[1]}"]')
    page.locator(f"#secmenu-{ids[1]} [aria-label='more repeats']").click()
    page.wait_for_function(
        "(id) => document.querySelector(`#${id} .menu-row`)"
        " && !document.querySelector('[data-stub]')",
        arg=f"secmenu-{ids[2]}",
    )
    assert studio.unexplained() == []

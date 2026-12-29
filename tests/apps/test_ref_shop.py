"""Reference app 3 (examples/reference_apps/shop): YumiScript Market, a shop with a catalogue, a session cart, a checkout, a LOCAL payment simulator and an admin area (std.web, SQLite).

HTTP level: every route and its error paths: catalogue filters, cart rules, delivery and card validation, the payment outcomes, the signed payment webhook (checked against Python's own
hmac), stock handling (no overselling under parallel buyers, goods back on failure / cancel / refund / expiry), admin sign-in with its guard, order and product management, CSRF, XSS,
SQL injection strings, and that a card number is never stored.  Browser level (Chromium via Playwright, 375x667 and 1280x800): a customer buys, pays, and the order shows in the admin.
Without Playwright / Chromium the browser tests are SKIPPED with the reason (NOT MEASURED).
Run from tests/apps: python3 -m unittest -v test_ref_shop   (the harness: one_app_test.sh NAME test_ref_shop)"""
import concurrent.futures
import hashlib
import hmac
import json
import re
import tempfile
import time
import unittest
import urllib.parse

import appsupport as A
import refsupport as R

ADMIN_PW = "admin pass 123"
SECRET = "test-webhook-secret-0123456789"
QUIET = {"RATE_LIMIT": "1000000", "AUTH_LIMIT": "1000000", "ADMIN_LIMIT": "1000000", "WEBHOOK_LIMIT": "1000000", "ADMIN_PASSWORD": ADMIN_PW, "PAYMENT_WEBHOOK_SECRET": SECRET}
DELIVERY = {"name": "Ann Lee", "email": "ann@example.com", "address": "1 Main Street", "city": "Oslo", "postcode": "0150"}
GOOD_CARD, DECLINED, NO_FUNDS = "4242 4242 4242 4242", "4000 0000 0000 0002", "4000 0000 0000 9995"


def tok(c, path="/product/oak-desk-lamp"):
    return R.csrf_of(c.get(path).text)


def pid(app, slug):
    return app.sql("SELECT id FROM products WHERE slug = ?", (slug,))[0][0]


def stock(app, slug):
    return app.sql("SELECT stock FROM products WHERE slug = ?", (slug,))[0][0]


def add(app, c, slug, qty=1):
    return c.post("/cart/add", {"csrf": tok(c), "product": pid(app, slug), "qty": qty})


def checkout(c, **over):
    data = dict(DELIVERY, csrf=tok(c, "/checkout"))
    data.update(over)
    return c.post("/checkout", data)


def pay(c, ref, card=GOOD_CARD, expiry="12/30", cvc="123"):
    return c.post("/pay/" + ref, {"csrf": tok(c), "card": card, "expiry": expiry, "cvc": cvc})


def ref_of(resp):
    m = re.search(r"/(?:pay|order)/(ord_[0-9a-f]{16})", resp.header("Location") or "")
    assert m, "no order reference in %r (%s)" % (resp.header("Location"), resp.text[:200])
    return m.group(1)


def buy(app, slug="travel-bottle", qty=1, card=GOOD_CARD, c=None, **over):
    """A whole purchase over HTTP; returns (client, ref)."""
    c = c or app.client()
    add(app, c, slug, qty)
    ref = ref_of(checkout(c, **over))
    pay(c, ref, card)
    return c, ref


def status_of(app, ref):
    return app.sql("SELECT status FROM orders WHERE ref = ?", (ref,))[0][0]


def sign(body, secret=SECRET):
    return hmac.new(secret.encode(), body.encode(), hashlib.sha256).hexdigest()


def event(ref, amount, kind="payment.succeeded", id=None):
    return json.dumps({"id": id or "evt_" + hashlib.sha1(("%s%s%s" % (ref, kind, time.time())).encode()).hexdigest()[:12], "type": kind, "order": ref, "amount": amount})


def hook(c, body, signature="auto", secret=SECRET, content_type="application/json"):
    headers = {"Content-Type": content_type}
    if signature == "auto":
        signature = sign(body, secret)
    if signature is not None:
        headers["X-Signature"] = signature
    return c.request("POST", "/webhooks/payment", body=body, headers=headers, origin=False)


def admin_login(app, password=ADMIN_PW, name="admin", client=None):
    c = client or app.client()
    t = R.csrf_of(c.get("/admin/login").text)
    return c, c.post("/admin/login", {"csrf": t, "username": name, "password": password})


def admin(app):
    c, r = admin_login(app)
    assert r.status == 303, r.text[:300]
    return c


class Case(unittest.TestCase):
    env = QUIET

    @classmethod
    def setUpClass(cls):
        cls.app = R.App("shop", env=cls.env)

    @classmethod
    def tearDownClass(cls):
        cls.app.close()


class TestCatalog(Case):
    def test_home_and_catalogue(self):
        c = self.app.client()
        home = c.get("/")
        self.assertEqual(home.status, 200)
        self.assertEqual(len(re.findall(r'<li class="product">', home.text)), 4)
        self.assertIn("Everyday things", home.text)
        self.assertIn("Demo shop: payments are simulated", home.text)
        page1 = c.get("/catalog")
        self.assertEqual(len(re.findall(r'<li class="product">', page1.text)), 6)
        self.assertIn("12 product(s)", page1.text)
        self.assertIn("Page 1 of 2", page1.text)
        page2 = c.get("/catalog?page=2")
        self.assertEqual(len(re.findall(r'<li class="product">', page2.text)), 6)
        self.assertIn("Page 2 of 2", page2.text)
        slugs = re.findall(r'<h3><a href="/product/([a-z-]+)"', page1.text + page2.text)
        self.assertEqual(len(set(slugs)), 12)
        self.assertEqual(len(re.findall(r'<li class="product">', c.get("/catalog?page=99").text)), 6, "a page past the end shows the last one")
        self.assertEqual(len(re.findall(r'<li class="product">', c.get("/catalog?page=abc").text)), 6)

    def test_filters_search_and_sorting(self):
        c = self.app.client()
        self.assertIn("3 product(s) in Audio", c.get("/catalog?category=Audio").text)
        self.assertIn("12 product(s)", c.get("/catalog?category=Garden").text, "an unknown category is no filter")
        self.assertIn("12 product(s)", c.get("/catalog?category=audio").text)
        self.assertIn('1 product(s) matching "lamp"', c.get("/catalog?q=lamp").text)
        coffee = self.app.sql("SELECT COUNT(*) FROM products WHERE active = 1 AND (name LIKE '%coffee%' OR summary LIKE '%coffee%' OR description LIKE '%coffee%')")[0][0]
        self.assertGreaterEqual(coffee, 1)
        self.assertIn("%d product(s)" % coffee, c.get("/catalog?q=coffee").text)
        self.assertIn("0 product(s)", c.get("/catalog?q=100%25").text, "% is a character, not a wildcard")
        self.assertIn("0 product(s)", c.get("/catalog?q=_").text)
        self.assertIn("Nothing matches", c.get("/catalog?q=zzzzzz").text)
        self.assertIn("1 product(s) in Desk matching", c.get("/catalog?q=lamp&category=Desk").text)
        self.assertEqual(c.get("/catalog?q=" + "x" * 5000).status, 200)

        def prices(sort):
            html = c.get("/catalog?sort=" + sort).text
            return [float(x) for x in re.findall(r'<p class="price">€([0-9.]+)', html)]
        asc = prices("price_asc")
        self.assertEqual(asc, sorted(asc))
        self.assertEqual(asc[0], 22.0)
        desc = prices("price_desc")
        self.assertEqual(desc, sorted(desc, reverse=True))
        self.assertEqual(desc[0], 129.0)
        names = re.findall(r'<h3><a href="/product/[a-z-]+">([^<]+)<', c.get("/catalog?sort=name").text)
        self.assertEqual(names, sorted(names, key=str.lower))
        self.assertEqual(c.get("/catalog?sort=1;DROP%20TABLE%20products").status, 200)

    def test_injection_strings_are_just_text(self):
        c = self.app.client()
        for q in ["' OR 1=1 --", "\"; DROP TABLE products; --", "%27%20OR%20%271%27%3D%271", "<script>alert(1)</script>", "\\", "' UNION SELECT name FROM sqlite_master --"]:
            r = c.get("/catalog?q=" + urllib.parse.quote(q))
            self.assertEqual(r.status, 200, q)
            self.assertIn("0 product(s)", r.text)
            self.assertNotIn("<script>alert(1)</script>", r.text)
        self.assertEqual(self.app.sql("SELECT COUNT(*) FROM products")[0][0], 12)

    def test_product_page(self):
        c = self.app.client()
        r = c.get("/product/oak-desk-lamp")
        self.assertEqual(r.status, 200)
        self.assertIn("<h1>Oak desk lamp</h1>", r.text)
        self.assertIn("€49.00", r.text)
        self.assertIn('action="/cart/add"', r.text)
        self.assertEqual(len(re.findall(r'<option value="\d+">', r.text)), 10, "a quantity choice is at most 10")
        few = c.get("/product/pocket-speaker").text
        self.assertIn("Only 3 left.", few)
        self.assertEqual(len(re.findall(r'<option value="\d+">', few)), 3)
        out = c.get("/product/studio-microphone").text
        self.assertIn("Sold out", out)
        self.assertNotIn('action="/cart/add"', out)

    def test_unknown_products_are_404(self):
        c = self.app.client()
        for slug in ["nope", "OAK-DESK-LAMP", "oak_desk_lamp", "../etc/passwd", "oak-desk-lamp%00", "a" * 80, "%3Cscript%3E"]:
            self.assertEqual(c.get("/product/" + slug).status, 404, slug)

    def test_health_and_unknown_routes(self):
        c = self.app.client()
        self.assertEqual(c.get("/health").json(), {"status": "ok", "products": 12})
        self.assertEqual(c.get("/nope").status, 404)
        self.assertEqual(c.request("DELETE", "/cart").status, 405)
        self.assertEqual(c.get("/webhooks/payment").status, 405)

    def test_every_page_is_complete_html(self):
        c = self.app.client()
        for path in ["/", "/catalog", "/product/oak-desk-lamp", "/cart", "/admin/login"]:
            t = c.get(path).text
            self.assertIn('<html lang="en">', t)
            self.assertIn('name="viewport"', t)
            self.assertEqual(len(re.findall(r"<h1[ >]", t)), 1, path)
            self.assertNotIn("{{", t)
            self.assertNotIn("{%", t)
            self.assertNotIn("style=", t, "the CSP forbids inline styles")
            for label_for in re.findall(r'<label[^>]* for="([^"]+)"', t):
                self.assertIn('id="%s"' % label_for, t, "%s: label for %s" % (path, label_for))

    def test_headers_and_cookie(self):
        c = self.app.client()
        r = c.get("/catalog")
        csp = r.header("Content-Security-Policy")
        self.assertIn("default-src 'self'", csp)
        self.assertNotIn("unsafe-inline", csp)
        self.assertEqual(r.header("X-Frame-Options"), "DENY")
        self.assertEqual(r.header("X-Content-Type-Options"), "nosniff")
        cookie = r.all_headers("Set-Cookie")[0]
        for flag in ("yumiscript_sid=", "HttpOnly", "SameSite=Strict", "Path=/"):
            self.assertIn(flag, cookie)
        self.assertEqual(c.get("/static/shop.css").status, 200)
        self.assertEqual(c.get("/static/shop.js").status, 200)
        self.assertEqual(c.get("/static/../src/app.yus").status, 404)
        self.assertEqual(c.get("/static/").status, 404)


class TestCart(Case):
    def test_add_update_remove_and_count(self):
        c = self.app.client()
        r = add(self.app, c, "oak-desk-lamp", 2)
        self.assertEqual((r.status, r.header("Location")), (303, "/cart"))
        page = c.get("/cart")
        self.assertIn("Oak desk lamp was added to your cart.", page.text)
        self.assertNotIn("was added", c.get("/cart").text, "the message is shown once")
        self.assertRegex(page.text, r'id="cart-count">2<')
        self.assertIn("€98.00", page.text)
        add(self.app, c, "oak-desk-lamp", 1)
        self.assertIn("€147.00", c.get("/cart").text)
        add(self.app, c, "travel-bottle", 3)
        t = c.get("/cart")
        self.assertIn("€213.00", t.text)
        self.assertRegex(t.text, r'id="cart-count">6<')
        # update
        r = c.post("/cart/update", {"csrf": R.csrf_of(t.text), "product": pid(self.app, "oak-desk-lamp"), "qty": 1})
        self.assertEqual(r.status, 303)
        self.assertIn("€115.00", c.get("/cart").text)
        c.post("/cart/update", {"csrf": tok(c), "product": pid(self.app, "travel-bottle"), "qty": 0})
        self.assertNotIn("Insulated travel bottle", c.get("/cart").text)
        # remove
        r = c.post("/cart/remove", {"csrf": tok(c), "product": pid(self.app, "oak-desk-lamp")})
        self.assertEqual(r.status, 303)
        self.assertIn("Your cart is empty", c.get("/cart").text)

    def test_the_price_comes_from_the_database_not_the_browser(self):
        c = self.app.client()
        r = c.post("/cart/add", {"csrf": tok(c), "product": pid(self.app, "oak-desk-lamp"), "qty": 1, "price": "0.01", "price_cents": "1", "unit_cents": "1"})
        self.assertEqual(r.status, 303)
        self.assertIn("€49.00", c.get("/cart").text)

    def test_carts_are_private_to_a_session(self):
        a, b = self.app.client(), self.app.client()
        add(self.app, a, "felt-desk-mat")
        self.assertIn("Felt desk mat", a.get("/cart").text)
        self.assertNotIn("Felt desk mat", b.get("/cart").text)

    def test_quantity_rules(self):
        c = self.app.client()
        t = tok(c)
        p = pid(self.app, "steel-pen-set")
        for qty in ["0", "-1", "11", "abc", "", "1.5", "999999999999", " "]:
            r = c.post("/cart/add", {"csrf": t, "product": p, "qty": qty})
            self.assertEqual(r.header("Location"), "/product/steel-pen-set", qty)
        self.assertIn("Choose a quantity from 1 to 10.", c.get("/product/steel-pen-set").text)
        self.assertIn("Your cart is empty", c.get("/cart").text)
        add(self.app, c, "steel-pen-set", 8)
        r = add(self.app, c, "steel-pen-set", 3)
        self.assertEqual(r.header("Location"), "/product/steel-pen-set")
        self.assertIn("You can buy at most 10 of one product.", c.get("/product/steel-pen-set").text)
        self.assertRegex(c.get("/cart").text, r'id="cart-count">8<')

    def test_more_than_the_stock_is_refused(self):
        c = self.app.client()
        r = add(self.app, c, "pocket-speaker", 4)
        self.assertEqual(r.header("Location"), "/product/pocket-speaker")
        self.assertIn("Only 3 of Pocket speaker left.", c.get("/product/pocket-speaker").text)
        add(self.app, c, "pocket-speaker", 2)
        r = add(self.app, c, "pocket-speaker", 2)
        self.assertEqual(r.header("Location"), "/product/pocket-speaker", "2 in the cart + 2 more is more than 3")
        r = add(self.app, c, "studio-microphone", 1)
        self.assertEqual(r.header("Location"), "/product/studio-microphone", "a sold-out product cannot be added")

    def test_bad_products_and_ids(self):
        c = self.app.client()
        t = tok(c)
        for p in ["", "0", "-5", "abc", "99999", "1;DROP", "1 OR 1=1"]:
            self.assertEqual(c.post("/cart/add", {"csrf": t, "product": p, "qty": 1}).status, 404, p)
        self.assertEqual(c.post("/cart/update", {"csrf": t, "product": 5, "qty": 1}).status, 404, "a product that is not in the cart")
        self.assertEqual(c.post("/cart/remove", {"csrf": t, "product": 5}).status, 404)
        self.app.sql("INSERT INTO products (slug, name, category, summary, description, price_cents, stock, tone, active, created_at) VALUES ('hidden-one', 'Hidden', 'Desk', 's', 'd', 100, 5, 1, 0, 1)")
        self.assertEqual(c.post("/cart/add", {"csrf": t, "product": pid(self.app, "hidden-one"), "qty": 1}).status, 404, "an inactive product cannot be bought")
        self.assertEqual(c.get("/product/hidden-one").status, 404)

    def test_all_cart_posts_need_the_token_and_a_same_site_origin(self):
        c = self.app.client()
        add(self.app, c, "linen-apron")
        p = pid(self.app, "linen-apron")
        t = tok(c)
        for path, data in [("/cart/add", {"product": p, "qty": 1}), ("/cart/update", {"product": p, "qty": 2}), ("/cart/remove", {"product": p}), ("/checkout", dict(DELIVERY))]:
            with self.subTest(path=path):
                self.assertEqual(c.post(path, data).status, 403, "no token")
                self.assertEqual(c.post(path, dict(data, csrf="0" * 32)).status, 403, "wrong token")
                self.assertEqual(c.post(path, dict(data, csrf=t), origin="http://evil.example").status, 403, "foreign origin")
                self.assertEqual(c.post(path, None, json_body=dict(data, csrf=t)).status, 403, "JSON is not a form")
        self.assertIn("Linen apron", c.get("/cart").text)

    def test_a_product_that_went_off_sale_leaves_the_cart(self):
        c = self.app.client()
        add(self.app, c, "packing-cubes")
        self.assertIn("Packing cubes", c.get("/cart").text)
        self.app.sql("UPDATE products SET active = 0 WHERE slug = 'packing-cubes'")
        self.assertNotIn("Packing cubes", c.get("/cart").text)
        self.app.sql("UPDATE products SET active = 1 WHERE slug = 'packing-cubes'")

    def test_a_cart_that_asks_for_too_much_blocks_the_checkout(self):
        c = self.app.client()
        n = self.app.sql("SELECT COUNT(*) FROM orders")[0][0]
        add(self.app, c, "cast-iron-pan", 2)
        self.app.sql("UPDATE products SET stock = 1 WHERE slug = 'cast-iron-pan'")
        page = c.get("/cart")
        self.assertIn("only 1 left", page.text)
        self.assertNotIn('href="/checkout"', page.text)
        r = c.get("/checkout")
        self.assertEqual(r.header("Location"), "/cart")
        t = R.csrf_of(page.text)
        self.assertEqual(c.post("/checkout", dict(DELIVERY, csrf=t)).header("Location"), "/cart")
        self.assertEqual(self.app.sql("SELECT COUNT(*) FROM orders")[0][0], n, "no order is created for a cart that cannot be served")
        self.app.sql("UPDATE products SET stock = 9 WHERE slug = 'cast-iron-pan'")


class TestCheckout(Case):
    def test_an_empty_cart_cannot_check_out(self):
        c = self.app.client()
        self.assertEqual((c.get("/checkout").status, c.get("/checkout").header("Location")), (303, "/cart"))
        self.assertEqual(c.post("/checkout", dict(DELIVERY, csrf=tok(c))).header("Location"), "/cart")

    def test_field_rules(self):
        c = self.app.client()
        add(self.app, c, "linen-apron")
        t = tok(c, "/checkout")
        n = self.app.sql("SELECT COUNT(*) FROM orders")[0][0]
        cases = [({"name": ""}, "is required"), ({"name": "n" * 81}, "at most 80"), ({"email": "nope"}, "must be an email address"), ({"email": ""}, "is required"),
                 ({"address": ""}, "is required"), ({"city": "   "}, "is required"), ({"postcode": "ab"}, "at least 3"), ({"postcode": "<b>x</b>"}, "invalid format"), ({"postcode": "1" * 13}, "at most 12")]
        for over, text in cases:
            with self.subTest(**over):
                r = c.post("/checkout", dict(DELIVERY, csrf=t, **over))
                self.assertEqual(r.status, 422)
                self.assertIn(text, r.text)
                self.assertIn('role="alert"', r.text)
                self.assertIn('aria-invalid="true"', r.text)
        self.assertEqual(self.app.sql("SELECT COUNT(*) FROM orders")[0][0], n, "no order for a bad form")
        r = c.post("/checkout", dict(DELIVERY, csrf=t, name="", city="Kept City"))
        self.assertIn('value="Kept City"', r.text)

    def test_placing_an_order_takes_the_stock_and_empties_the_cart(self):
        c = self.app.client()
        before = stock(self.app, "felt-desk-mat")
        add(self.app, c, "felt-desk-mat", 2)
        add(self.app, c, "steel-pen-set", 1)
        page = c.get("/checkout")
        self.assertEqual(page.status, 200)
        self.assertIn("2 × Felt desk mat", page.text)
        self.assertIn("€88.00", page.text)
        r = checkout(c, name="  Ann Lee  ")
        self.assertEqual(r.status, 303)
        ref = ref_of(r)
        self.assertEqual(r.header("Location"), "/pay/" + ref)
        self.assertEqual(stock(self.app, "felt-desk-mat"), before - 2)
        row = self.app.sql("SELECT status, total_cents, customer_name, email FROM orders WHERE ref = ?", (ref,))[0]
        self.assertEqual(row, ("pending", 8800, "Ann Lee", "ann@example.com"))
        self.assertEqual(self.app.sql("SELECT name, unit_cents, qty FROM order_items WHERE order_id = (SELECT id FROM orders WHERE ref = ?) ORDER BY id", (ref,)), [("Felt desk mat", 3200, 2), ("Steel pen set", 2400, 1)])
        self.assertIn("Your cart is empty", c.get("/cart").text)
        self.assertRegex(ref, r"^ord_[0-9a-f]{16}$")

    def test_the_price_is_the_one_in_the_database_when_the_order_is_placed(self):
        c = self.app.client()
        add(self.app, c, "travel-bottle", 1)
        self.app.sql("UPDATE products SET price_cents = 2500 WHERE slug = 'travel-bottle'")
        try:
            ref = ref_of(checkout(c))
            self.assertEqual(self.app.sql("SELECT total_cents FROM orders WHERE ref = ?", (ref,))[0][0], 2500)
        finally:
            self.app.sql("UPDATE products SET price_cents = 2200 WHERE slug = 'travel-bottle'")


class TestPayment(Case):
    def test_approved_card(self):
        c = self.app.client()
        add(self.app, c, "pour-over-set", 1)
        r = checkout(c)
        ref = ref_of(r)
        page = c.get("/pay/" + ref)
        self.assertEqual(page.status, 200)
        self.assertIn("Pay €42.00", page.text)
        self.assertIn("4242 4242 4242 4242", page.text)
        r = pay(c, ref)
        self.assertEqual((r.status, r.header("Location")), (303, "/order/" + ref))
        self.assertEqual(status_of(self.app, ref), "paid")
        order = c.get("/order/" + ref)
        self.assertIn("Payment received. Thank you for your order.", order.text)
        self.assertIn('class="badge st-paid" id="status">paid<', order.text)
        self.assertIn("1 × Pour-over coffee set", order.text)
        self.assertEqual(self.app.sql("SELECT outcome, last4, amount_cents FROM payments WHERE order_id = (SELECT id FROM orders WHERE ref = ?)", (ref,)), [("succeeded", "4242", 4200)])
        self.assertEqual(self.app.sql("SELECT kind FROM payment_events WHERE order_id = (SELECT id FROM orders WHERE ref = ?)", (ref,)), [("payment.succeeded",)])
        # a paid order cannot be paid again
        again = c.get("/pay/" + ref)
        self.assertEqual((again.status, again.header("Location")), (303, "/order/" + ref))
        self.assertEqual(pay(c, ref).header("Location"), "/order/" + ref)
        self.assertEqual(self.app.sql("SELECT COUNT(*) FROM payments WHERE order_id = (SELECT id FROM orders WHERE ref = ?)", (ref,))[0][0], 1)

    def test_declined_cards_fail_the_order_and_give_the_goods_back(self):
        for card, message in [(DECLINED, "The card was declined by the bank."), (NO_FUNDS, "The card has insufficient funds."), ("4111 1111 1111 1111", "This is not a test card")]:
            with self.subTest(card=card):
                c = self.app.client()
                before = stock(self.app, "linen-apron")
                add(self.app, c, "linen-apron", 2)
                ref = ref_of(checkout(c))
                self.assertEqual(stock(self.app, "linen-apron"), before - 2)
                r = pay(c, ref, card)
                self.assertEqual(r.header("Location"), "/order/" + ref)
                self.assertEqual(status_of(self.app, ref), "failed")
                self.assertEqual(stock(self.app, "linen-apron"), before, "the goods are back")
                page = c.get("/order/" + ref)
                self.assertIn(message, page.text)
                self.assertIn("The payment failed, nothing was charged.", page.text)
                # try again puts the same items in the cart
                r = c.post("/order/%s/retry" % ref, {"csrf": R.csrf_of(page.text)})
                self.assertEqual(r.header("Location"), "/cart")
                self.assertIn("2", re.search(r'id="qty-\d+"[^>]*>.*?selected>(\d+)<', c.get("/cart").text, re.S).group(1))
                self.assertIn("Linen apron", c.get("/cart").text)

    def test_retry_is_only_for_failed_or_cancelled_orders(self):
        c, ref = buy(self.app, "travel-bottle")
        t = tok(c)
        r = c.post("/order/%s/retry" % ref, {"csrf": t})
        self.assertEqual(r.header("Location"), "/order/" + ref)
        self.assertIn("Your cart is empty", c.get("/cart").text)

    def test_card_field_rules(self):
        c = self.app.client()
        add(self.app, c, "travel-bottle")
        ref = ref_of(checkout(c))
        t = tok(c, "/pay/" + ref)
        cases = [({"card": ""}, "card", "is required"), ({"card": "4242 4242 4242 4241"}, "card", "not a valid card number"), ({"card": "4242-4242-abcd-4242"}, "card", "not a valid card number"),
                 ({"card": "42"}, "card", "not a valid card number"), ({"expiry": ""}, "expiry", "is required"), ({"expiry": "13/30"}, "expiry", "must look like"), ({"expiry": "1230"}, "expiry", "must look like"),
                 ({"expiry": "01/20"}, "expiry", "in the past"), ({"cvc": ""}, "cvc", "is required"), ({"cvc": "12"}, "cvc", "3 or 4 digits"), ({"cvc": "12a"}, "cvc", "3 or 4 digits"), ({"cvc": "12345"}, "cvc", "3 or 4 digits")]
        for over, field, text in cases:
            with self.subTest(**over):
                data = {"csrf": t, "card": GOOD_CARD, "expiry": "12/30", "cvc": "123"}
                data.update(over)
                r = c.post("/pay/" + ref, data)
                self.assertEqual(r.status, 422)
                self.assertIn(text, r.text)
                self.assertIn('id="%s-err"' % field, r.text)
                self.assertNotIn("4242 4242 4242 4241", r.text, "the card number is never sent back")
        self.assertEqual(status_of(self.app, ref), "pending")
        self.assertEqual(self.app.sql("SELECT COUNT(*) FROM payments WHERE order_id = (SELECT id FROM orders WHERE ref = ?)", (ref,))[0][0], 0)
        self.assertEqual(pay(c, ref, "4242-4242-4242-4242", "12/30", "1234").header("Location"), "/order/" + ref, "dashes and a 4-digit CVC are fine")
        self.assertEqual(status_of(self.app, ref), "paid")

    def test_the_card_number_is_never_stored_or_logged(self):
        marker = "4000000000009995"
        c = self.app.client()
        add(self.app, c, "travel-bottle")
        ref = ref_of(checkout(c))
        pay(c, ref, "4000 0000 0000 9995")
        self.assertEqual(self.app.sql("SELECT last4 FROM payments ORDER BY id DESC LIMIT 1")[0][0], "9995")
        self.app.sql("PRAGMA wal_checkpoint(FULL)")
        found = []
        for p in self.app.data.rglob("*"):
            if p.is_file():
                blob = p.read_bytes()
                if marker.encode() in blob or b"4000 0000 0000 9995" in blob:
                    found.append(str(p.name))
        self.assertEqual(found, [], "the card number must not be written anywhere")
        self.assertNotIn(marker, self.app.stderr())

    def test_unknown_and_malformed_references(self):
        c = self.app.client()
        for ref in ["ord_0000000000000000", "ord_ffffffffffffffff"]:
            for path in ["/pay/", "/order/"]:
                self.assertEqual(c.get(path + ref).status, 404)
        for ref in ["nope", "ord_123", "ord_ZZZZZZZZZZZZZZZZ", "ORD_0000000000000000", "ord_00000000000000000", "1"]:
            self.assertEqual(c.get("/order/" + ref).status, 404, ref)
            self.assertEqual(c.get("/pay/" + ref).status, 404, ref)
        t = tok(c)
        self.assertEqual(c.post("/pay/ord_0000000000000000", {"csrf": t, "card": GOOD_CARD, "expiry": "12/30", "cvc": "123"}).status, 404)
        self.assertEqual(c.post("/order/ord_0000000000000000/retry", {"csrf": t}).status, 404)


class TestWebhook(Case):
    def order(self, slug="travel-bottle"):
        c = self.app.client()
        add(self.app, c, slug)
        ref = ref_of(checkout(c))
        total = self.app.sql("SELECT total_cents FROM orders WHERE ref = ?", (ref,))[0][0]
        return c, ref, total

    def test_a_signed_event_pays_the_order_once(self):
        c, ref, total = self.order()
        body = event(ref, total, id="evt_paid_once_1")
        r = hook(c, body)
        self.assertEqual((r.status, r.json()), (200, {"result": "applied"}))
        self.assertEqual(status_of(self.app, ref), "paid")
        r = hook(c, body)
        self.assertEqual((r.status, r.json()), (200, {"result": "duplicate"}), "the same event again changes nothing")
        self.assertEqual(self.app.sql("SELECT COUNT(*) FROM payment_events WHERE event_id = 'evt_paid_once_1'")[0][0], 1)
        r = hook(c, event(ref, total, "payment.failed", id="evt_late_fail_1"))
        self.assertEqual((r.status, r.json()), (200, {"result": "ignored"}), "a paid order is not failed by a later event")
        self.assertEqual(status_of(self.app, ref), "paid")

    def test_a_failed_event_gives_the_goods_back(self):
        c, ref, total = self.order("linen-apron")
        before = stock(self.app, "linen-apron")
        r = hook(c, event(ref, total, "payment.failed", id="evt_fail_back_1"))
        self.assertEqual(r.json(), {"result": "applied"})
        self.assertEqual(status_of(self.app, ref), "failed")
        self.assertEqual(stock(self.app, "linen-apron"), before + 1)

    def test_the_signature_is_checked(self):
        c, ref, total = self.order()
        body = event(ref, total, id="evt_sig_1")
        for sig, why in [(None, "missing"), ("", "empty"), ("0" * 64, "wrong"), (sign(body)[:-2] + "00", "one byte off"), (sign(body)[:60], "short"), (sign(body, "other-secret"), "another secret"), (sign(body + " "), "another body")]:
            r = hook(c, body, signature=sig)
            self.assertEqual(r.status, 401, why)
            self.assertEqual(r.json(), {"error": "bad_signature"})
        self.assertEqual(status_of(self.app, ref), "pending")
        self.assertEqual(self.app.sql("SELECT COUNT(*) FROM payment_events WHERE event_id = 'evt_sig_1'")[0][0], 0)
        self.assertEqual(hook(c, body, signature=sign(body).upper()).status, 200, "hex case does not matter")

    def test_malformed_events(self):
        c, ref, total = self.order()
        for body in ["[1, 2]", "{}", json.dumps({"id": "evt_x1", "type": "refund", "order": ref, "amount": total}), json.dumps({"id": "e", "type": "payment.failed", "order": ref, "amount": total}),
                     json.dumps({"id": "evt_nn1", "type": "payment.failed", "order": ref})]:
            r = hook(c, body)
            self.assertEqual((r.status, r.json()), (400, {"error": "bad_event"}), body)
        self.assertEqual(hook(c, "{}").json(), {"error": "bad_event"})
        self.assertEqual(status_of(self.app, ref), "pending")

    def test_unknown_order_and_wrong_amount(self):
        c, ref, total = self.order()
        r = hook(c, event("ord_0000000000000000", 100, id="evt_unknown_1"))
        self.assertEqual((r.status, r.json()), (404, {"error": "unknown_order"}))
        r = hook(c, event(ref, total + 1, id="evt_amount_1"))
        self.assertEqual((r.status, r.json()), (422, {"error": "amount_mismatch"}))
        self.assertEqual(status_of(self.app, ref), "pending")
        self.assertEqual(self.app.sql("SELECT COUNT(*) FROM payment_events WHERE event_id IN ('evt_unknown_1', 'evt_amount_1')")[0][0], 0)

    def test_transport_rules(self):
        c, ref, total = self.order()
        body = event(ref, total, id="evt_transport_1")
        self.assertEqual(hook(c, body, content_type="text/plain").status, 415)
        self.assertEqual(hook(c, body, content_type="application/x-www-form-urlencoded").status, 415, "only JSON is accepted, a browser form never reaches the signature check")
        self.assertEqual(c.request("POST", "/webhooks/payment", body="x" * 400000, headers={"Content-Type": "application/json", "X-Signature": "0" * 64}, origin=False).status, 413)
        self.assertEqual(c.request("PUT", "/webhooks/payment", body=body, headers={"Content-Type": "application/json"}, origin=False).status, 405)
        self.assertEqual(status_of(self.app, ref), "pending")


class TestWithoutConfiguredSecret(unittest.TestCase):
    def test_no_secret_in_the_environment_means_nobody_outside_can_sign(self):
        env = dict(QUIET)
        del env["PAYMENT_WEBHOOK_SECRET"]
        app = R.App("shop", env=env)
        try:
            c = app.client()
            add(app, c, "travel-bottle")
            ref = ref_of(checkout(c))
            total = app.sql("SELECT total_cents FROM orders WHERE ref = ?", (ref,))[0][0]
            body = event(ref, total, id="evt_nosecret_1")
            for secret in ["", "guess", SECRET]:
                self.assertEqual(hook(c, body, signature=sign(body, secret)).status, 401)
            self.assertEqual(pay(c, ref).header("Location"), "/order/" + ref)
            self.assertEqual(status_of(app, ref), "paid", "the simulator still works with its own random secret")
        finally:
            app.close()


class TestParallelBuyers(unittest.TestCase):
    def rush(self, app, buyers, quantity):
        """Everybody stands at the checkout with the form open before the first one pays: a buyer who comes later finds the shelf empty and has no form."""
        waiting = []
        for i in range(buyers):
            c = app.client()
            add(app, c, "pocket-speaker", quantity)
            waiting.append((c, tok(c, "/checkout")))
        with concurrent.futures.ThreadPoolExecutor(buyers) as ex:
            return list(ex.map(lambda one: one[0].post("/checkout", dict(DELIVERY, csrf=one[1])).header("Location") or "", waiting))

    def test_nobody_buys_the_same_last_item_twice(self):
        app = R.App("shop", env=QUIET)
        try:
            self.assertEqual(stock(app, "pocket-speaker"), 3)

            places = self.rush(app, 12, 1)
            made = [p for p in places if p.startswith("/pay/")]
            self.assertEqual(len(made), 3, places)
            self.assertEqual(stock(app, "pocket-speaker"), 0)
            self.assertEqual(app.sql("SELECT COALESCE(SUM(qty), 0) FROM order_items WHERE product_id = ?", (pid(app, "pocket-speaker"),))[0][0], 3)
            self.assertEqual(app.sql("SELECT COUNT(*) FROM orders")[0][0], 3)
            self.assertEqual([p for p in places if not p.startswith("/pay/")], ["/cart"] * 9)
        finally:
            app.close()

    def test_two_buyers_of_two_out_of_three_one_wins(self):
        app = R.App("shop", env=QUIET)
        try:
            places = sorted(self.rush(app, 2, 2))
            self.assertTrue(places[0] == "/cart" and places[1].startswith("/pay/"), places)
            self.assertEqual(stock(app, "pocket-speaker"), 1)
        finally:
            app.close()

    def test_parallel_payments_of_distinct_orders(self):
        app = R.App("shop", env=QUIET)
        try:
            def go(i):
                c, ref = buy(app, "travel-bottle", 1)
                return status_of(app, ref)
            with concurrent.futures.ThreadPoolExecutor(10) as ex:
                states = list(ex.map(go, range(10)))
            self.assertEqual(states, ["paid"] * 10)
            self.assertEqual(stock(app, "travel-bottle"), 70)
        finally:
            app.close()


class TestExpiry(unittest.TestCase):
    def test_an_unpaid_order_is_released_after_the_waiting_time(self):
        app = R.App("shop", env=dict(QUIET, PENDING_SECONDS="2"))
        try:
            c = app.client()
            add(app, c, "pocket-speaker", 3)
            ref = ref_of(checkout(c))
            self.assertEqual(stock(app, "pocket-speaker"), 0)
            self.assertIn("Sold out", app.client().get("/product/pocket-speaker").text)
            time.sleep(3.2)
            self.assertIn("Only 3 left.", app.client().get("/product/pocket-speaker").text, "the goods are on sale again")
            self.assertEqual(status_of(app, ref), "cancelled")
            self.assertEqual(stock(app, "pocket-speaker"), 3)
            self.assertEqual(c.get("/pay/" + ref).header("Location"), "/order/" + ref)
            page = c.get("/order/" + ref)
            self.assertIn("Try again with the same items", page.text)
            self.assertEqual(pay(c, ref).header("Location"), "/order/" + ref)
            self.assertEqual(app.sql("SELECT COUNT(*) FROM payments")[0][0], 0, "an expired order cannot be paid")
        finally:
            app.close()


class TestAdmin(Case):
    def test_everything_under_admin_needs_a_session(self):
        c = self.app.client()
        for path in ["/admin", "/admin/orders", "/admin/orders/1", "/admin/products", "/admin/orders?status=paid"]:
            r = c.get(path)
            self.assertEqual((r.status, r.header("Location")), (303, "/admin/login"), path)
        for path in ["/admin/orders/1/status", "/admin/products", "/admin/products/1", "/admin/logout"]:
            r = c.post(path, {"csrf": "x", "status": "shipped"})
            self.assertEqual((r.status, r.header("Location")), (303, "/admin/login"), path)
        self.assertEqual(c.get("/admin/nothing").status, 404)
        self.assertNotIn("Admin</a>", c.get("/catalog").text.split("</header>")[0], "no admin link for customers")

    def test_login_logout_and_session_rotation(self):
        c = self.app.client()
        c.get("/admin/login")
        before = c.cookies["yumiscript_sid"]
        c2, r = admin_login(self.app, client=c)
        self.assertEqual((r.status, r.header("Location")), (303, "/admin"))
        self.assertNotEqual(c.cookies["yumiscript_sid"], before)
        self.assertEqual(c.get("/admin").status, 200)
        old = self.app.client()
        old.cookies["yumiscript_sid"] = before
        self.assertEqual(old.get("/admin").status, 303, "the id from before the sign-in is dead")
        self.assertEqual((c.get("/admin/login").status, c.get("/admin/login").header("Location")), (303, "/admin"))
        stolen = c.cookies["yumiscript_sid"]
        self.assertEqual(c.post("/admin/logout", {"csrf": "bad"}).status, 403)
        r = c.post("/admin/logout", {"csrf": tok(c, "/admin")})
        self.assertEqual((r.status, r.header("Location")), (303, "/"))
        thief = self.app.client()
        thief.cookies["yumiscript_sid"] = stolen
        self.assertEqual(thief.get("/admin").status, 303)

    def test_wrong_credentials(self):
        for name, pw in [("admin", "wrong"), ("root", ADMIN_PW), ("", ""), ("admin", ""), ("ADMIN", ADMIN_PW), ("admin", ADMIN_PW + " ")]:
            c, r = admin_login(self.app, pw, name)
            self.assertIn(r.status, (401, 422), (name, pw))
            self.assertIn("Wrong name or password." if r.status == 401 else "Enter the name and the password.", r.text)
            self.assertEqual(c.get("/admin").status, 303)
        c, r = admin_login(self.app, "x" * 200)
        self.assertEqual(r.status, 422)

    def test_a_customer_session_is_no_admin_session(self):
        c, ref = buy(self.app, "travel-bottle")
        self.assertEqual(c.get("/admin").status, 303)
        self.assertEqual(c.get("/admin/orders").status, 303)

    def test_order_list_filters_and_detail(self):
        a = admin(self.app)
        c, ref = buy(self.app, "felt-desk-mat", 1)
        c2 = self.app.client()
        add(self.app, c2, "felt-desk-mat", 1)
        pending = ref_of(checkout(c2))
        html = a.get("/admin/orders").text
        self.assertIn(ref, html)
        self.assertIn(pending, html)
        self.assertIn('class="badge st-paid">paid<', html)
        paid_only = a.get("/admin/orders?status=paid").text
        self.assertIn(ref, paid_only)
        self.assertNotIn(pending, paid_only)
        self.assertIn("order(s)", a.get("/admin/orders?status=bogus").text)
        self.assertEqual(a.get("/admin/orders?page=zzz").status, 200)
        oid = self.app.sql("SELECT id FROM orders WHERE ref = ?", (ref,))[0][0]
        d = a.get("/admin/orders/%d" % oid)
        self.assertEqual(d.status, 200)
        self.assertIn("Ann Lee", d.text)
        self.assertIn("1 × Felt desk mat", d.text)
        self.assertIn("card ...4242 succeeded", d.text)
        self.assertIn('id="to-shipped"', d.text)
        self.assertEqual(a.get("/admin/orders/99999").status, 404)
        for bad in ["0", "abc", "-1", "1.5"]:
            self.assertEqual(a.get("/admin/orders/" + bad).status, 404, bad)

    def test_status_changes_and_stock(self):
        a = admin(self.app)
        slug = "carry-on-backpack"
        before = stock(self.app, slug)
        c, ref = buy(self.app, slug, 2)
        oid = self.app.sql("SELECT id FROM orders WHERE ref = ?", (ref,))[0][0]
        t = tok(a, "/admin/orders/%d" % oid)

        def move(to, token=None):
            return a.post("/admin/orders/%d/status" % oid, {"csrf": token or t, "status": to})
        self.assertEqual(move("shipped", "0" * 32).status, 403)
        self.assertEqual(status_of(self.app, ref), "paid")
        self.assertEqual(move("paid").header("Location"), "/admin/orders/%d" % oid)
        self.assertIn("That change is not possible for this order.", a.get("/admin/orders/%d" % oid).text)
        self.assertEqual(move("nonsense").status, 422)
        self.assertEqual(move("shipped").status, 303)
        self.assertEqual(status_of(self.app, ref), "shipped")
        self.assertIn("Order marked as shipped.", a.get("/admin/orders/%d" % oid).text)
        self.assertEqual(stock(self.app, slug), before - 2)
        self.assertIn("Your order is on its way.", c.get("/order/" + ref).text)
        move("cancelled")
        self.assertEqual(status_of(self.app, ref), "shipped", "a shipped order cannot be cancelled")
        move("refunded")
        self.assertEqual(status_of(self.app, ref), "refunded")
        self.assertEqual(stock(self.app, slug), before, "a refund puts the goods back")
        d = a.get("/admin/orders/%d" % oid).text
        self.assertIn("This order is final.", d)
        self.assertNotIn('id="to-', d)
        move("shipped")
        self.assertEqual(status_of(self.app, ref), "refunded")
        self.assertEqual(a.post("/admin/orders/99999/status", {"csrf": t, "status": "shipped"}).status, 404)

    def test_cancelling_a_pending_order_restocks(self):
        a = admin(self.app)
        c = self.app.client()
        before = stock(self.app, "packing-cubes")
        add(self.app, c, "packing-cubes", 4)
        ref = ref_of(checkout(c))
        self.assertEqual(stock(self.app, "packing-cubes"), before - 4)
        oid = self.app.sql("SELECT id FROM orders WHERE ref = ?", (ref,))[0][0]
        a.post("/admin/orders/%d/status" % oid, {"csrf": tok(a, "/admin"), "status": "cancelled"})
        self.assertEqual(status_of(self.app, ref), "cancelled")
        self.assertEqual(stock(self.app, "packing-cubes"), before)

    def test_dashboard_counts(self):
        a = admin(self.app)
        buy(self.app, "felt-desk-mat", 1)
        buy(self.app, "felt-desk-mat", 1, card=DECLINED)
        html = a.get("/admin").text
        counts = {k: int(v) for k, v in re.findall(r'id="n-(\w+)">(\d+)<', html)}
        for k in ("pending", "paid", "shipped", "failed", "cancelled", "refunded"):
            n = self.app.sql("SELECT COUNT(*) FROM orders WHERE status = ?", (k,))[0][0]
            self.assertEqual(counts[k], n, k)
        revenue = self.app.sql("SELECT COALESCE(SUM(total_cents), 0) FROM orders WHERE status IN ('paid', 'shipped')")[0][0]
        self.assertIn('id="revenue">€%d.%02d<' % (revenue // 100, revenue % 100), html)

    def test_pagination_of_orders(self):
        app = R.App("shop", env=QUIET)
        try:
            for i in range(12):
                buy(app, "travel-bottle", 1)
            a = admin(app)
            p1 = a.get("/admin/orders").text
            p2 = a.get("/admin/orders?page=2").text
            self.assertEqual(len(re.findall(r'<a href="/admin/orders/\d+">', p1)), 10)
            self.assertEqual(len(re.findall(r'<a href="/admin/orders/\d+">', p2)), 2)
            self.assertIn("Page 1 of 2", p1)
            self.assertIn("12 order(s)", p1)
            self.assertEqual(len(re.findall(r'<a href="/admin/orders/\d+">', a.get("/admin/orders?page=50").text)), 2)
        finally:
            app.close()

    def test_products_edit(self):
        a = admin(self.app)
        html = a.get("/admin/products").text
        self.assertEqual(len(re.findall(r'class="stockrow"', html)), self.app.sql("SELECT COUNT(*) FROM products")[0][0])
        p = pid(self.app, "linen-apron")
        t = R.csrf_of(html)
        r = a.post("/admin/products/%d" % p, {"csrf": t, "price": "31.25", "stock": "17", "active": "1"})
        self.assertEqual(r.status, 303)
        self.assertEqual(self.app.sql("SELECT price_cents, stock, active FROM products WHERE id = ?", (p,))[0], (3125, 17, 1))
        self.assertIn("€31.25", self.app.client().get("/product/linen-apron").text)
        a.post("/admin/products/%d" % p, {"csrf": t, "price": "28.00", "stock": "30"})
        self.assertEqual(self.app.sql("SELECT active FROM products WHERE id = ?", (p,))[0][0], 0, "an unchecked box means off sale")
        self.assertEqual(self.app.client().get("/product/linen-apron").status, 404)
        self.assertNotIn("Linen apron", self.app.client().get("/catalog?q=linen").text)
        a.post("/admin/products/%d" % p, {"csrf": t, "price": "28.00", "stock": "30", "active": "1"})
        for bad in [{"price": "0", "stock": "1"}, {"price": "abc", "stock": "1"}, {"price": "1.234", "stock": "1"}, {"price": "5", "stock": "-1"}, {"price": "5", "stock": "x"}, {"price": "", "stock": ""}]:
            r = a.post("/admin/products/%d" % p, dict(bad, csrf=t, active="1"))
            self.assertEqual(r.status, 303)
            self.assertIn("not saved", a.get("/admin/products").text, bad)
            self.assertEqual(self.app.sql("SELECT price_cents, stock FROM products WHERE id = ?", (p,))[0], (2800, 30), bad)
        self.assertEqual(a.post("/admin/products/99999", {"csrf": t, "price": "5", "stock": "1"}).status, 404)
        self.assertEqual(a.post("/admin/products/%d" % p, {"csrf": "0" * 32, "price": "5", "stock": "1"}).status, 403)

    def test_products_create(self):
        a = admin(self.app)
        t = tok(a, "/admin/products")
        good = {"csrf": t, "name": "Ceramic mug", "category": "Kitchen", "summary": "A mug.", "description": "Holds about 300 ml of coffee.", "price": "9.90", "stock": "12"}
        r = a.post("/admin/products", good)
        self.assertEqual((r.status, r.header("Location")), (303, "/admin/products"))
        self.assertIn("Product created: /product/ceramic-mug", a.get("/admin/products").text)
        page = self.app.client().get("/product/ceramic-mug")
        self.assertEqual(page.status, 200)
        self.assertIn("€9.90", page.text)
        r = a.post("/admin/products", good)
        self.assertEqual(r.status, 303)
        self.assertEqual(self.app.client().get("/product/ceramic-mug-2").status, 200, "a taken slug gets a number")
        n = self.app.sql("SELECT COUNT(*) FROM products")[0][0]
        for over, text in [({"name": ""}, "is required"), ({"name": "!!!"}, "needs letters or digits"), ({"name": "n" * 81}, "at most 80"), ({"category": "Garden"}, "must be one of"),
                           ({"summary": ""}, "is required"), ({"description": ""}, "is required"), ({"price": "free"}, "must be an amount"), ({"stock": "-3"}, "whole number")]:
            with self.subTest(**over):
                r = a.post("/admin/products", dict(good, **over))
                self.assertEqual(r.status, 422)
                self.assertIn(text, r.text)
                self.assertIn('role="alert"', r.text)
        self.assertEqual(self.app.sql("SELECT COUNT(*) FROM products")[0][0], n)
        r = a.post("/admin/products", dict(good, price="bad", summary="Kept summary"))
        self.assertIn('value="Kept summary"', r.text)

    def test_customer_text_is_escaped_in_every_page(self):
        evil = "<script>alert(1)</script>"
        c = self.app.client()
        add(self.app, c, "packing-cubes")
        ref = ref_of(checkout(c, name=evil, address="<img src=x onerror=alert(2)>"))
        a = admin(self.app)
        oid = self.app.sql("SELECT id FROM orders WHERE ref = ?", (ref,))[0][0]
        for html in [a.get("/admin/orders").text, a.get("/admin/orders/%d" % oid).text, c.get("/order/" + ref).text, c.get("/pay/" + ref).text]:
            self.assertNotIn("<script>alert(1)", html)
            self.assertNotIn("<img src=x", html)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", a.get("/admin/orders/%d" % oid).text)


class TestAdminGuard(unittest.TestCase):
    def test_lockout_after_failures(self):
        app = R.App("shop", env=dict(QUIET, LOGIN_FAILURES="3", LOGIN_LOCKOUT="2"))
        try:
            codes = [admin_login(app, "wrong %d" % i)[1].status for i in range(3)]
            self.assertEqual(codes, [401, 401, 429])
            c, r = admin_login(app, ADMIN_PW)
            self.assertEqual(r.status, 429, "the right password does not open a locked sign-in")
            self.assertTrue(int(r.header("Retry-After")) >= 1)
            self.assertEqual(c.get("/admin").status, 303)
            time.sleep(2.6)
            self.assertEqual(admin_login(app, ADMIN_PW)[1].status, 303)
        finally:
            app.close()

    def test_rate_limit_of_the_login_form(self):
        app = R.App("shop", env=dict(QUIET, AUTH_LIMIT="5", LOGIN_FAILURES="1000"))
        try:
            c = app.client()
            self.assertEqual([c.get("/admin/login").status for _ in range(7)], [200] * 5 + [429] * 2)
            self.assertTrue(int(c.get("/admin/login").header("Retry-After")) >= 1)
            self.assertEqual(c.get("/catalog").status, 200)
        finally:
            app.close()

    def test_the_admin_is_off_without_a_password(self):
        env = dict(QUIET)
        del env["ADMIN_PASSWORD"]
        app = R.App("shop", env=env)
        try:
            c = app.client()
            page = c.get("/admin/login")
            self.assertEqual(page.status, 200)
            r = c.post("/admin/login", {"csrf": R.csrf_of(page.text), "username": "admin", "password": ""})
            self.assertEqual(r.status, 503)
            self.assertIn("not configured", r.text)
            r = c.post("/admin/login", {"csrf": R.csrf_of(page.text), "username": "admin", "password": "admin"})
            self.assertEqual(r.status, 503)
            self.assertEqual(c.get("/admin").status, 303)
        finally:
            app.close()

    def test_another_admin_name_from_the_environment(self):
        app = R.App("shop", env=dict(QUIET, ADMIN_USER="boss"))
        try:
            self.assertEqual(admin_login(app, name="admin")[1].status, 401)
            self.assertEqual(admin_login(app, name="boss")[1].status, 303)
        finally:
            app.close()


class TestRateLimit(unittest.TestCase):
    def test_a_client_that_floods_the_shop_is_slowed_down(self):
        app = R.App("shop", env=dict(QUIET, RATE_LIMIT="20"))
        try:
            c = app.client()
            codes = [c.get("/catalog").status for _ in range(25)]
            self.assertEqual(codes[:20], [200] * 20)
            self.assertEqual(set(codes[20:]), {429})
            r = c.get("/catalog")
            self.assertEqual(r.status, 429)
            self.assertEqual(r.header("Retry-After"), "60")
        finally:
            app.close()


class TestUnits(unittest.TestCase):
    def test_rules_payments_and_store_in_yumiscript(self):
        d = tempfile.mkdtemp(prefix="shop_unit_")
        r = R.run_unit("shop", "examples/reference_apps/shop/tests/test_shop.yus", env={"TEST_DATA": d})
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("shop rules, payments and store: ok", r.stdout)


@unittest.skipIf(R.sync_playwright is None, "Playwright is not installed: NOT MEASURED")
@unittest.skipIf(R.chrome_path() is None, "no Chromium executable (set YUMI_TEST_CHROME): NOT MEASURED")
class TestBrowser(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = R.App("shop", env=QUIET)
        cls.b = R.Browser()

    @classmethod
    def tearDownClass(cls):
        cls.b.close()
        cls.app.close()

    def purchase(self, page, mobile, product_query, product_name, card, expect):
        base = self.app.base
        click = (lambda loc: loc.tap()) if mobile else (lambda loc: loc.click())
        page.goto(base + "/")
        R.assert_no_horizontal_scroll(self, page, "home")
        self.assertTrue(page.locator("h1").is_visible())
        click(page.locator("a.btn", has_text="Browse the catalogue"))
        page.wait_for_url("**/catalog")
        R.assert_no_horizontal_scroll(self, page, "catalogue")
        self.assertEqual(page.locator("li.product").count(), 6)
        page.fill("#q", product_query)
        click(page.locator("form.filters button[type=submit]"))
        page.wait_for_url("**q=*")
        self.assertEqual(page.locator("li.product").count(), 1)
        click(page.locator("li.product h3 a"))
        page.wait_for_url("**/product/*")
        self.assertEqual(page.locator("h1").inner_text(), product_name)
        R.assert_no_horizontal_scroll(self, page, "product")
        page.select_option("#qty", "2")
        click(page.locator("form.buy button[type=submit]"))
        page.wait_for_url("**/cart")
        self.assertIn("was added to your cart", page.locator(".flash").inner_text())
        self.assertEqual(page.locator("#cart-count").inner_text(), "2")
        R.assert_no_horizontal_scroll(self, page, "cart")
        click(page.locator("a.btn", has_text="Checkout"))
        page.wait_for_url("**/checkout")
        R.assert_no_horizontal_scroll(self, page, "checkout")
        # an incomplete form shows its errors and keeps what was typed
        page.fill("#name", "Browser Buyer")
        click(page.locator("form.form button[type=submit]"))
        page.wait_for_selector(".alert")
        self.assertTrue(page.locator("#email-err").is_visible())
        self.assertEqual(page.input_value("#name"), "Browser Buyer")
        R.assert_no_horizontal_scroll(self, page, "checkout errors")
        page.fill("#email", "buyer@example.com")
        page.fill("#address", "5 Test Street")
        page.fill("#city", "Bergen")
        page.fill("#postcode", "5003")
        click(page.locator("form.form button[type=submit]"))
        page.wait_for_url("**/pay/ord_*")
        ref = page.url.rsplit("/", 1)[1]
        R.assert_no_horizontal_scroll(self, page, "payment")
        # a wrong card is explained, then the right one is typed (the script groups the digits)
        page.fill("#card", "1234123412341234")
        page.fill("#expiry", "12/30")
        page.fill("#cvc", "123")
        click(page.locator("form.form button[type=submit]"))
        page.wait_for_selector("#card-err")
        self.assertIn("not a valid card number", page.locator("#card-err").inner_text())
        page.fill("#card", card.replace(" ", ""))
        self.assertEqual(page.input_value("#card"), card, "the digits are grouped by the script")
        page.fill("#expiry", "12/30")
        page.fill("#cvc", "123")
        click(page.locator("form.form button[type=submit]"))
        page.wait_for_url("**/order/" + ref)
        self.assertEqual(page.locator("#status").text_content(), expect)
        R.assert_no_horizontal_scroll(self, page, "order")
        return ref

    def admin_marks_shipped(self, page, mobile, ref):
        base = self.app.base
        click = (lambda loc: loc.tap()) if mobile else (lambda loc: loc.click())
        page.goto(base + "/admin/login")
        R.assert_no_horizontal_scroll(self, page, "admin login")
        page.fill("#username", "admin")
        page.fill("#password", ADMIN_PW)
        click(page.locator("form.form button[type=submit]"))
        page.wait_for_url(base + "/admin")
        R.assert_no_horizontal_scroll(self, page, "admin")
        page.goto(base + "/admin/orders")
        R.assert_no_horizontal_scroll(self, page, "admin orders")
        link = page.locator("a", has_text=ref)
        self.assertTrue(link.is_visible(), "the new order shows in the admin list")
        row = page.locator("tr", has=page.locator("a", has_text=ref))
        self.assertIn("paid", row.inner_text().lower())
        self.assertIn("Browser Buyer", row.inner_text())
        click(link)
        page.wait_for_url("**/admin/orders/*")
        R.assert_no_horizontal_scroll(self, page, "admin order")
        self.assertEqual(page.locator("#status").text_content(), "paid")
        page.once("dialog", lambda d: d.accept())
        click(page.locator("#to-shipped"))
        page.wait_for_selector("#status:has-text('shipped')")
        page.goto(base + "/admin/products")
        R.assert_no_horizontal_scroll(self, page, "admin products")

    def drive(self, width, height, mobile):
        page = self.b.page(width, height, mobile=mobile)
        page.expect_errors = True              # an incomplete checkout form and a bad card are answered with 422 on purpose
        try:
            before = self.app.sql("SELECT stock FROM products WHERE slug = 'pour-over-set'")[0][0]
            ref = self.purchase(page, mobile, "pour-over", "Pour-over coffee set", GOOD_CARD, "paid")
            self.assertEqual(self.app.sql("SELECT stock FROM products WHERE slug = 'pour-over-set'")[0][0], before - 2)
            self.admin_marks_shipped(page, mobile, ref)
            self.assertEqual(status_of(self.app, ref), "shipped")
            problems = [p for p in page.problems if not re.match(r"http 422: ", p) and "Failed to load resource" not in p]
            self.assertEqual(problems, [])
        finally:
            page.ctx.close()

    def test_a_customer_buys_and_the_admin_ships_on_a_phone(self):
        self.drive(375, 667, True)

    def test_a_customer_buys_and_the_admin_ships_on_a_desktop(self):
        self.drive(1280, 800, False)

    def test_a_declined_card_ends_in_a_failed_order_and_a_retry(self):
        page = self.b.page(1280, 800)
        page.expect_errors = True
        try:
            before = self.app.sql("SELECT stock FROM products WHERE slug = 'cast-iron-pan'")[0][0]
            ref = self.purchase(page, False, "cast iron", "Cast iron pan", DECLINED, "failed")
            self.assertIn("The card was declined by the bank.", page.locator(".flash").inner_text())
            self.assertEqual(self.app.sql("SELECT stock FROM products WHERE slug = 'cast-iron-pan'")[0][0], before)
            page.locator("button", has_text="Try again with the same items").click()
            page.wait_for_url("**/cart")
            self.assertTrue(page.locator("li.line", has_text="Cast iron pan").is_visible())
            self.assertEqual(page.locator("#cart-count").inner_text(), "2")
        finally:
            page.ctx.close()

    def test_every_page_fits_a_360_px_screen(self):
        page = self.b.page(360, 640, mobile=True)
        try:
            c = self.app.client()
            add(self.app, c, "wireless-headphones", 3)
            add(self.app, c, "oak-desk-lamp", 1)
            ref = ref_of(checkout(c, name="A very long customer name " + "x" * 50, address="Averyveryverylongstreetname " * 4))
            for path in ["/", "/catalog", "/catalog?q=zzzz", "/product/wireless-headphones", "/product/studio-microphone", "/cart", "/checkout", "/pay/" + ref, "/order/" + ref, "/admin/login", "/nope"]:
                page.context.add_cookies([{"name": "yumiscript_sid", "value": c.cookies["yumiscript_sid"], "url": self.app.base}]) if c.cookies else None
                page.goto(self.app.base + path)
                R.assert_no_horizontal_scroll(self, page, path)
            a = admin(self.app)
            page.context.add_cookies([{"name": "yumiscript_sid", "value": a.cookies["yumiscript_sid"], "url": self.app.base}])
            oid = self.app.sql("SELECT id FROM orders WHERE ref = ?", (ref,))[0][0]
            for path in ["/admin", "/admin/orders", "/admin/orders/%d" % oid, "/admin/products"]:
                page.goto(self.app.base + path)
                R.assert_no_horizontal_scroll(self, page, path)
        finally:
            page.ctx.close()

    def test_dark_scheme(self):
        page = self.b.page(375, 667, mobile=True, scheme="dark")
        try:
            page.goto(self.app.base + "/catalog")
            self.assertEqual(page.evaluate("getComputedStyle(document.body).backgroundColor"), "rgb(13, 21, 20)")
        finally:
            page.ctx.close()


if __name__ == "__main__":
    unittest.main()

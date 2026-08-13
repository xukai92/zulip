"use strict";

const assert = require("node:assert/strict");

const {zrequire} = require("./lib/namespace.cjs");
const {run_test} = require("./lib/test.cjs");
const $ = require("./lib/zjquery.cjs");

const html_widget = zrequire("html_widget");

let message_handler;
window.addEventListener = (type, fn) => {
    if (type === "message") {
        message_handler = fn;
    }
};

function make_widget({url = "/widgets/abc123"} = {}) {
    const $iframe = $("<iframe>");
    const content_window = {};
    // zjquery's [0] is a plain stub; extend it so the sizing code can run.
    $iframe[0].style = {height: "", minHeight: ""};
    $iframe[0].contentWindow = content_window;

    const $elem = $("<div>");
    let sent = null;
    const event_handler = html_widget.activate({
        $elem,
        callback: (data) => {
            sent = data;
        },
        extra_data: {url},
        message: {id: 5},
    });

    return {
        $elem,
        $iframe,
        content_window,
        event_handler,
        get_sent: () => sent,
        send: (data) => message_handler({source: content_window, data}),
    };
}

run_test("activate builds iframe and controls", () => {
    const {event_handler, $iframe} = make_widget();

    assert.equal($iframe.attr("src"), "/widgets/abc123");
    assert.equal($iframe.attr("sandbox"), "allow-scripts allow-forms allow-modals");
    assert.ok($iframe.hasClass("web-widget-iframe"));
    assert.equal(typeof event_handler, "function");
});

run_test("resize message is handled locally and not forwarded", () => {
    const w = make_widget();

    w.send({type: "zulip_widget_resize", height: 500});

    assert.equal(w.get_sent(), null);
    assert.equal(w.$iframe[0].style.height, "500px");
    assert.equal(w.$iframe[0].style.minHeight, "0px");
});

run_test("interact message is forwarded", () => {
    const w = make_widget();

    w.send({answer: "yes"});

    assert.deepEqual(w.get_sent(), {type: "interact", payload: {answer: "yes"}});
});

run_test("resize height is clamped to the cap", () => {
    const w = make_widget();

    w.send({type: "zulip_widget_resize", height: 100000});

    // getComputedStyle is unavailable in the test env, so the default cap
    // (600px) is used.
    assert.equal(w.$iframe[0].style.height, "600px");
});

run_test("nonsense resize heights are ignored", () => {
    const w = make_widget();

    w.send({type: "zulip_widget_resize", height: -5});
    assert.equal(w.get_sent(), null);
    assert.equal(w.$iframe[0].style.height, "");

    w.send({type: "zulip_widget_resize", height: "bogus"});
    assert.equal(w.$iframe[0].style.height, "");
});

run_test("extra_data schema tolerates reply_mode", () => {
    const parsed = html_widget.html_widget_extra_data_schema.parse({
        url: "/widgets/x",
        reply_mode: "none",
    });
    assert.equal(parsed.url, "/widgets/x");
    assert.equal(parsed.reply_mode, undefined);
});

"use strict";

const assert = require("node:assert/strict");

const {zrequire} = require("./lib/namespace.cjs");
const {run_test} = require("./lib/test.cjs");
const $ = require("./lib/zjquery.cjs");

const html_widget = zrequire("html_widget");

window.addEventListener = () => {};

run_test("activate builds a sandboxed iframe and returns an event handler", () => {
    const $iframe = $("<iframe>");
    const $elem = $("<div>");

    const event_handler = html_widget.activate({
        $elem,
        callback() {},
        extra_data: {url: "/widgets/abc123"},
        message: {id: 5},
    });

    assert.equal($iframe.attr("src"), "/widgets/abc123");
    assert.equal($iframe.attr("sandbox"), "allow-scripts allow-forms allow-modals");
    assert.equal(typeof event_handler, "function");
});

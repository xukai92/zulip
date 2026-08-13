import $ from "jquery";
import * as z from "zod/mini";

import type {Message} from "./message_store.ts";
import type {Event} from "./poll_widget.ts";

export const html_widget_extra_data_schema = z.object({
    url: z.string(),
});

export type HtmlWidgetExtraData = z.infer<typeof html_widget_extra_data_schema>;

export type HtmlWidgetOutboundData = {
    type: "interact";
    payload: unknown;
};

// The widget reports its content height through this channel; we handle it
// entirely client-side (sizing the iframe) and never forward it to the
// submessage transport, so sizing chatter generates no bot traffic.
export const WIDGET_RESIZE_MESSAGE_TYPE = "zulip_widget_resize";

// Legacy default height used for widgets that never report a size.
const LEGACY_MIN_HEIGHT = 240;

type HtmlWidgetState = {
    last_reported: number | null;
    reader_height: number | null;
    expanded: boolean;
};

const iframe_by_message = new Map<number, JQuery<HTMLElement>>();
const state_by_message = new Map<number, HtmlWidgetState>();
const expand_button_by_message = new Map<number, JQuery<HTMLElement>>();
const widget_container_by_message = new Map<number, JQuery<HTMLElement>>();

function clamp(value: number, min: number, max: number): number {
    return Math.min(Math.max(value, min), max);
}

function parse_css_length(value: string | null, fallback: number): number {
    const match = /^([\d.]+)(px|vh)?$/.exec((value ?? "").trim());
    if (!match) {
        return fallback;
    }
    const amount = Number.parseFloat(match[1]!);
    if (match[2] === "vh") {
        return (amount * window.innerHeight) / 100;
    }
    return amount;
}

function get_css_variable(iframe: HTMLIFrameElement, name: string, fallback: number): number {
    try {
        return parse_css_length(getComputedStyle(iframe).getPropertyValue(name), fallback);
    } catch {
        return fallback;
    }
}

function get_state(message_id: number): HtmlWidgetState {
    let state = state_by_message.get(message_id);
    if (state === undefined) {
        state = {last_reported: null, reader_height: null, expanded: false};
        state_by_message.set(message_id, state);
    }
    return state;
}

function toggle_expand_button(message_id: number, visible: boolean, expanded: boolean): void {
    const $button = expand_button_by_message.get(message_id);
    const $container = widget_container_by_message.get(message_id);
    if (!$button || !$container) {
        return;
    }
    $button.toggle(visible);
    $button.toggleClass("expanded", expanded);
    $button.attr("title", expanded ? "Collapse widget" : "Expand widget");
    $button.text(expanded ? "✕" : "⛶");
    $container.toggleClass("expanded", expanded);
}

function update_height(message_id: number): void {
    const $iframe = iframe_by_message.get(message_id);
    const iframe = $iframe?.[0] as HTMLIFrameElement | undefined;
    if (!iframe) {
        return;
    }

    const state = get_state(message_id);
    if (state.last_reported === null && state.reader_height === null) {
        // No sizing information yet; keep the legacy fixed height.
        return;
    }

    const max = get_css_variable(iframe, "--web-widget-max-height", 600);
    const min = get_css_variable(iframe, "--web-widget-min-height", 100);
    const maximize = get_css_variable(iframe, "--web-widget-maximize-height", 1000);

    let height: number;
    if (state.expanded && state.last_reported !== null) {
        height = clamp(state.last_reported, min, maximize);
    } else if (state.reader_height !== null) {
        height = clamp(state.reader_height, min, max);
    } else if (state.last_reported !== null) {
        height = clamp(state.last_reported, min, max);
    } else {
        height = min;
    }

    iframe.style.height = `${height}px`;
    iframe.style.minHeight = "0px";

    // Show the expand affordance only when content is being clipped by the cap.
    const show_expand = state.last_reported !== null && state.last_reported > max;
    toggle_expand_button(message_id, show_expand, state.expanded);
}

export function activate({
    $elem,
    callback,
    message,
    extra_data: {url},
}: {
    $elem: JQuery;
    callback: (data: HtmlWidgetOutboundData) => void;
    extra_data: HtmlWidgetExtraData;
    message: Message;
}): (events: Event[]) => void {
    const $container = $("<div>").addClass("web-widget");
    const $iframe = $("<iframe>");
    $iframe.attr("src", url);
    $iframe.attr("sandbox", "allow-scripts allow-forms allow-modals");
    $iframe.addClass("web-widget-iframe");
    const $expand = $("<button>").addClass("web-widget-expand").attr("type", "button");
    const $resize_handle = $("<div>").addClass("web-widget-resize-handle");
    $container.append($iframe);
    $container.append($expand);
    $container.append($resize_handle);
    $elem.append($container);

    iframe_by_message.set(message.id, $iframe);
    state_by_message.set(message.id, {last_reported: null, reader_height: null, expanded: false});
    expand_button_by_message.set(message.id, $expand);
    widget_container_by_message.set(message.id, $container);

    $expand.on("click", (e) => {
        e.stopPropagation();
        const state = get_state(message.id);
        state.expanded = !state.expanded;
        update_height(message.id);
    });

    $resize_handle.on("mousedown", (e) => {
        e.preventDefault();
        const start_y = e.clientY;
        const start_height = iframe_by_message.get(message.id)?.[0]?.clientHeight ?? LEGACY_MIN_HEIGHT;
        function on_move(move_event: MouseEvent): void {
            const state = get_state(message.id);
            state.reader_height = start_height + (move_event.clientY - start_y);
            state.expanded = false;
            update_height(message.id);
        }
        function on_up(): void {
            window.removeEventListener("mousemove", on_move);
            window.removeEventListener("mouseup", on_up);
        }
        window.addEventListener("mousemove", on_move);
        window.addEventListener("mouseup", on_up);
    });

    // The widget HTML is untrusted, AI-generated content running in a
    // sandboxed iframe; it reports feedback to the parent via postMessage.
    window.addEventListener("message", (event) => {
        const my_iframe = iframe_by_message.get(message.id);
        const iframe = my_iframe?.[0] as HTMLIFrameElement | undefined;
        if (!iframe || event.source !== iframe.contentWindow) {
            return;
        }
        const data = event.data;
        if (
            typeof data === "object" &&
            data !== null &&
            data.type === WIDGET_RESIZE_MESSAGE_TYPE
        ) {
            const height = data.height;
            if (typeof height === "number" && Number.isFinite(height) && height >= 0) {
                const state = get_state(message.id);
                state.last_reported = height;
                update_height(message.id);
            }
            return;
        }
        callback({type: "interact", payload: event.data});
    });

    function handle_events(events: Event[]): void {
        const iframe = iframe_by_message.get(message.id)?.[0] as HTMLIFrameElement | undefined;
        if (!iframe?.contentWindow) {
            return;
        }
        for (const event of events) {
            iframe.contentWindow.postMessage(event.data, "*");
        }
    }

    return handle_events;
}

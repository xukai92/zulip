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

// Maps a message id to the widget's iframe so that inbound submessage
// events can be forwarded into the iframe after it has been rendered.
const iframe_by_message = new Map<number, JQuery<HTMLElement>>();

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
    const $iframe = $("<iframe>");
    $iframe.attr("src", url);
    $iframe.attr("sandbox", "allow-scripts allow-forms allow-modals");
    $iframe.addClass("web-widget-iframe");
    $elem.append($iframe);
    iframe_by_message.set(message.id, $iframe);

    // The widget HTML is untrusted, AI-generated content running in a
    // sandboxed iframe; it reports feedback to the parent via postMessage,
    // and we forward that through the submessage transport.
    window.addEventListener("message", (event) => {
        const my_iframe = iframe_by_message.get(message.id);
        const iframe = my_iframe?.[0] as HTMLIFrameElement | undefined;
        if (!iframe || event.source !== iframe.contentWindow) {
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

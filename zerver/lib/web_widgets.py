from zerver.lib.validator import check_anything, check_dict, check_string


def validate_html_widget_interaction(data: object) -> None:
    # Interactions from an html_widget are produced by untrusted, AI-generated
    # code running in a sandboxed iframe, so we validate only that the event is
    # a dict with a string "type" (so clients can route it) and a "payload" of
    # any JSON type. Extra keys are permitted.
    check_dict(
        [
            ("type", check_string),
            ("payload", check_anything),
        ]
    )("html_widget interaction data", data)


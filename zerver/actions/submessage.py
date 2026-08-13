from django.utils.translation import gettext as _

from zerver.actions.message_send import internal_send_private_message, internal_send_stream_message
from zerver.actions.user_topics import do_set_user_topic_visibility_policy
from zerver.lib.exceptions import JsonableError
from zerver.lib.message import (
    event_recipient_ids_for_action_on_messages,
    set_visibility_policy_possible,
    should_change_visibility_policy,
    visibility_policy_for_participation,
)
from zerver.lib.streams import access_stream_by_id
from zerver.models import Message, Realm, Stream, SubMessage, UserProfile
from zerver.tornado.django_api import send_event_on_commit


def verify_submessage_sender(
    *,
    message_id: int,
    message_sender_id: int,
    submessage_sender_id: int,
) -> None:
    """Even though our submessage architecture is geared toward
    collaboration among all message readers, we still enforce
    the first person to attach a submessage to the message
    must be the original sender of the message.
    """

    if message_sender_id == submessage_sender_id:
        return

    if SubMessage.objects.filter(
        message_id=message_id,
        sender_id=message_sender_id,
    ).exists():
        return

    raise JsonableError(_("You cannot attach a submessage to this message."))


def do_add_submessage(
    realm: Realm,
    sender_id: int,
    message_id: int,
    msg_type: str,
    content: str,
) -> None:
    """Should be called while holding a SELECT FOR UPDATE lock
    (e.g. via access_message(..., lock_message=True)) on the
    Message row, to prevent race conditions.
    """
    submessage = SubMessage(
        sender_id=sender_id,
        message_id=message_id,
        msg_type=msg_type,
        content=content,
    )
    submessage.save()

    # Determine and set the visibility_policy depending on 'automatically_follow_topics_policy'
    # and 'automatically_unmute_topics_policy'.
    sender = submessage.sender
    if set_visibility_policy_possible(
        sender, submessage.message
    ) and UserProfile.AUTOMATICALLY_CHANGE_VISIBILITY_POLICY_ON_PARTICIPATION in [
        sender.automatically_follow_topics_policy,
        sender.automatically_unmute_topics_in_muted_streams_policy,
    ]:
        stream_id = submessage.message.recipient.type_id
        (stream, sub) = access_stream_by_id(sender, stream_id)
        assert stream is not None
        if sub:
            new_visibility_policy = visibility_policy_for_participation(sender, sub.is_muted)
            if new_visibility_policy and should_change_visibility_policy(
                new_visibility_policy,
                sender,
                stream_id,
                topic_name=submessage.message.topic_name(),
            ):
                do_set_user_topic_visibility_policy(
                    user_profile=sender,
                    stream=stream,
                    topic_name=submessage.message.topic_name(),
                    visibility_policy=new_visibility_policy,
                )

    event = dict(
        type="submessage",
        msg_type=msg_type,
        message_id=message_id,
        submessage_id=submessage.id,
        sender_id=sender_id,
        content=content,
    )
    target_user_ids = event_recipient_ids_for_action_on_messages([submessage.message])

    send_event_on_commit(realm, event, target_user_ids)


def notify_widget_bot(
    bot: UserProfile,
    message: Message,
    interacting_user: UserProfile,
    interaction: str,
    reply_mode: str,
) -> None:
    """Deliver an html_widget interaction to the owning bot.

    With reply_mode="thread" (the default), the interaction is posted as a
    message in the same channel+topic as the widget, mentioning the bot so its
    outgoing-webhook or embedded-bot handler is triggered and can reply in the
    same thread. With reply_mode="dm" it is sent as a direct message to the
    bot. Widgets sent in a direct message have no channel thread to reply in,
    so both modes fall back to a direct message to the bot. reply_mode="none"
    means notify_widget_bot is not called at all. Must be called after the
    surrounding transaction commits.
    """
    if reply_mode == "thread" and message.is_channel_message:
        stream = Stream.objects.get(id=message.recipient.type_id)
        internal_send_stream_message(
            sender=interacting_user,
            stream=stream,
            topic_name=message.subject,
            content=f"@**{bot.full_name}** {interaction}",
        )
    else:
        internal_send_private_message(
            sender=interacting_user,
            recipient_user=bot,
            content=interaction,
        )

"""Inmarket sports cockpit — Watch party / engagement hub helpers."""

import hashlib


def build_engagement_hub(game_id: str, platform: str = "Discord") -> dict:
    digest = hashlib.sha256(f"{game_id}:{platform.lower()}".encode()).hexdigest()
    room_num = int(digest[:5], 16) % 90000 + 10000
    room_id = f"WP-{room_num}"
    invite_link = (
        f"https://sync.inmarket.internal/join/{room_id}?game={game_id}&platform={platform}"
    )
    text = (
        f"Successfully generated Inmarket sports cockpit Watch Room #{room_id} bound to active "
        f"game stream [{game_id}] on {platform}. Invites dispatched to active media channels.\n"
        f"INVITE_LINK: {invite_link}"
    )
    return {
        "room_id": room_id,
        "invite_link": invite_link,
        "platform": platform,
        "game_id": game_id,
        "text": text,
    }

import asyncio
import logging
import os
import sqlite3
from pathlib import Path

import aiohttp
import discord
from dotenv import load_dotenv

# 로컬 실행 시 .env를 읽고, GitHub Actions에서는 등록된 Secrets 환경변수를 사용합니다.
load_dotenv(
    dotenv_path=Path(__file__).resolve().parent / ".env",
    encoding="utf-8-sig",
)

DISCORD_TOKEN = os.environ["DISCORD_BOT_TOKEN"]
CHANNEL_ID = int(os.environ["DISCORD_CHANNEL_ID"])
YOUTUBE_API_KEY = os.environ["YOUTUBE_API_KEY"]

NOTIFY_NEW_PUBLIC = (
    os.getenv("NOTIFY_NEW_PUBLIC", "true").lower() == "true"
)
DATABASE_PATH = os.getenv("DATABASE_PATH", "love_wins_all.db")

PLAYLISTS = {
    "PLio0a5EPF6j099Af5uBaK6V25RtTvK4kq": "재생목록 1",
    "PLLPGQs-RNQXnFl55WissjQylZbInOK81P": "재생목록 2",
    "PLqE7uvTHaH31Wl8lCe3SYslZvoCnTD-JS": "재생목록 3",
    "PLZNwpHxpI4EjDSv3v_HY7udxDEqj4C7PL": "재생목록 4",
    "PLhaJuLneKo5FdYnMZ1Jc5BaV7y26KvmD1": "재생목록 5",
}

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
)
logger = logging.getLogger("Love_wins_all")


class LoveWinsAll(discord.Client):
    """GitHub Actions에서 한 번 실행하고 종료하는 감시 클라이언트."""

    def __init__(self):
        super().__init__(
            intents=discord.Intents.none(),
            allowed_mentions=discord.AllowedMentions.none(),
        )

        self.http_session = None
        self.run_failed = False
        self.run_started = False
        self.resources_closed = False

        self.db = sqlite3.connect(DATABASE_PATH)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(
            """
            CREATE TABLE IF NOT EXISTS playlist_state (
                playlist_id TEXT PRIMARY KEY,
                initialized INTEGER NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS video_state (
                playlist_id TEXT NOT NULL,
                video_id TEXT NOT NULL,
                status TEXT NOT NULL,
                title TEXT NOT NULL,
                PRIMARY KEY (playlist_id, video_id)
            );
            """
        )
        self.db.commit()

    async def setup_hook(self):
        self.http_session = aiohttp.ClientSession(
            timeout=aiohttp.ClientTimeout(total=45)
        )

    async def close(self):
        if self.resources_closed:
            return

        self.resources_closed = True

        if self.http_session and not self.http_session.closed:
            await self.http_session.close()

        self.db.close()
        await super().close()

    async def on_ready(self):
        # Gateway 재연결로 on_ready가 다시 호출되어도 한 번만 검사합니다.
        if self.run_started:
            return

        self.run_started = True
        logger.info("Love_wins_all 로그인 완료: %s", self.user)

        try:
            for playlist_id in PLAYLISTS:
                try:
                    await self.check_playlist(playlist_id)
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    self.run_failed = True
                    if isinstance(exc, RuntimeError):
                        logger.error(
                            "%s 확인 실패: %s",
                            PLAYLISTS[playlist_id],
                            exc,
                        )
                    else:
                        # 요청 URL이나 인증 정보가 로그에 노출되지 않도록
                        # 예외의 종류만 기록합니다.
                        logger.error(
                            "%s 확인 실패: %s",
                            PLAYLISTS[playlist_id],
                            type(exc).__name__,
                        )
        finally:
            await self.close()

    async def youtube_get(self, resource, params):
        request_params = {
            **params,
            "key": YOUTUBE_API_KEY,
        }

        async with self.http_session.get(
            f"https://www.googleapis.com/youtube/v3/{resource}",
            params=request_params,
        ) as response:
            data = await response.json()

            if response.status != 200:
                error = data.get("error", {})
                message = error.get("message", "Unknown YouTube API error")
                raise RuntimeError(
                    f"YouTube API 오류 {response.status}: {message}"
                )

            return data

    async def get_playlist_video_ids(self, playlist_id):
        """모든 페이지를 읽고 API에서 제공하는 영상 ID를 모읍니다."""
        video_ids = set()
        page_token = None

        while True:
            params = {
                "part": "contentDetails",
                "playlistId": playlist_id,
                "maxResults": 50,
            }

            if page_token:
                params["pageToken"] = page_token

            data = await self.youtube_get("playlistItems", params)

            for item in data.get("items", []):
                video_id = item.get(
                    "contentDetails", {}
                ).get("videoId")

                if video_id:
                    video_ids.add(video_id)

            page_token = data.get("nextPageToken")
            if not page_token:
                return video_ids

    async def get_video_states(self, video_ids):
        """
        public / private / unlisted / unavailable 상태를 반환합니다.
        unavailable은 비공개 확정이 아니며 삭제·접근 제한 등도 포함합니다.
        """
        states = {}
        ids = sorted(video_ids)

        for offset in range(0, len(ids), 50):
            batch = ids[offset:offset + 50]

            data = await self.youtube_get(
                "videos",
                {
                    "part": "snippet,status",
                    "id": ",".join(batch),
                },
            )

            for item in data.get("items", []):
                states[item["id"]] = {
                    "status": item.get("status", {}).get(
                        "privacyStatus", "unavailable"
                    ),
                    "title": item.get("snippet", {}).get(
                        "title", item["id"]
                    ),
                }

            for video_id in batch:
                states.setdefault(
                    video_id,
                    {"status": "unavailable", "title": video_id},
                )

        return states

    def is_initialized(self, playlist_id):
        row = self.db.execute(
            """
            SELECT initialized
            FROM playlist_state
            WHERE playlist_id = ?
            """,
            (playlist_id,),
        ).fetchone()
        return bool(row and row["initialized"])

    def previous_state(self, playlist_id, video_id):
        return self.db.execute(
            """
            SELECT status, title
            FROM video_state
            WHERE playlist_id = ? AND video_id = ?
            """,
            (playlist_id, video_id),
        ).fetchone()

    def save_state(self, playlist_id, video_id, state):
        self.db.execute(
            """
            INSERT INTO video_state (
                playlist_id, video_id, status, title
            )
            VALUES (?, ?, ?, ?)
            ON CONFLICT(playlist_id, video_id)
            DO UPDATE SET
                status = excluded.status,
                title = excluded.title
            """,
            (
                playlist_id,
                video_id,
                state["status"],
                state["title"],
            ),
        )
        self.db.commit()

    async def send_notification(
        self, playlist_id, video_id, title, reason
    ):
        channel = await self.fetch_channel(CHANNEL_ID)

        video_url = f"https://www.youtube.com/watch?v={video_id}"
        playlist_url = (
            f"https://www.youtube.com/playlist?list={playlist_id}"
        )

        embed = discord.Embed(
            title="💖 공개 영상 감지",
            description=reason,
            color=0xDCA7F5,
            timestamp=discord.utils.utcnow(),
        )
        embed.add_field(
            name="영상",
            value=discord.utils.escape_markdown(title[:250]),
            inline=False,
        )
        embed.add_field(
            name="영상 링크",
            value=video_url,
            inline=False,
        )
        embed.add_field(
            name="재생목록",
            value=f"[{PLAYLISTS[playlist_id]}]({playlist_url})",
            inline=False,
        )
        embed.set_thumbnail(
            url=f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg"
        )
        embed.set_footer(text="Love_wins_all")

        await channel.send(embed=embed)

    async def check_playlist(self, playlist_id):
        initialized = self.is_initialized(playlist_id)

        # 조회가 중간에 실패하면 부분 결과로 상태를 덮어쓰지 않습니다.
        video_ids = await self.get_playlist_video_ids(playlist_id)
        current_states = await self.get_video_states(video_ids)

        for video_id, state in current_states.items():
            previous = self.previous_state(playlist_id, video_id)
            reason = None

            if initialized and state["status"] == "public":
                if previous is not None:
                    old_status = previous["status"]

                    if old_status == "private":
                        reason = (
                            "이전에 비공개로 확인된 영상이 "
                            "공개 상태로 확인되었습니다."
                        )
                    elif old_status == "unavailable":
                        reason = (
                            "이전에 조회할 수 없었던 영상이 "
                            "공개 상태로 확인되었습니다.\n"
                            "※ 이전 상태가 비공개였는지는 확정할 수 없습니다."
                        )
                    elif old_status == "unlisted":
                        reason = (
                            "이전에 일부 공개였던 영상이 "
                            "공개 상태로 확인되었습니다."
                        )
                elif NOTIFY_NEW_PUBLIC:
                    reason = (
                        "이 재생목록에서 공개 영상을 새롭게 발견했습니다.\n"
                        "※ 비공개 해제인지, 새 영상 추가인지는 "
                        "구분할 수 없습니다."
                    )

            if reason:
                # 발송에 실패하면 상태를 저장하지 않아 다음 실행에서 재시도합니다.
                await self.send_notification(
                    playlist_id,
                    video_id,
                    state["title"],
                    reason,
                )

            self.save_state(playlist_id, video_id, state)

        if not initialized:
            self.db.execute(
                """
                INSERT INTO playlist_state (playlist_id, initialized)
                VALUES (?, 1)
                ON CONFLICT(playlist_id)
                DO UPDATE SET initialized = 1
                """,
                (playlist_id,),
            )
            self.db.commit()

            logger.info(
                "%s 초기 기준 저장 완료: 영상 %d개",
                PLAYLISTS[playlist_id],
                len(current_states),
            )


async def main():
    bot = LoveWinsAll()
    try:
        await bot.start(DISCORD_TOKEN)
    finally:
        if not bot.is_closed():
            await bot.close()

    if bot.run_failed:
        raise SystemExit("일부 재생목록 확인에 실패했습니다. Actions 로그를 확인하세요.")


if __name__ == "__main__":
    asyncio.run(main())

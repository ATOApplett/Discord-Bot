import asyncio
import random

import discord
from discord import app_commands

import elo

SUITS = ["♠", "♥", "♦", "♣"]
RANKS = ["A", "2", "3", "4", "5", "6", "7", "8", "9", "10", "J", "Q", "K"]

HIT, STAND, DOUBLE = "🇭", "🇸", "🇩"   # letter reactions
ACCEPT, DECLINE = "✅", "❌"

INVITE_TIMEOUT = 60   # seconds the opponent has to accept
TURN_TIMEOUT = 90     # seconds per move before you auto-stand

busy = set()          # (guild_id, user_id) pairs currently in a duel


# ---------- Card logic (no Discord code in this section) ----------

def new_deck():
    deck = [(rank, suit) for rank in RANKS for suit in SUITS]
    random.shuffle(deck)
    return deck


def card_value(rank):
    if rank == "A":
        return 11
    if rank in ("J", "Q", "K"):
        return 10
    return int(rank)


def hand_value(cards):
    total = sum(card_value(rank) for rank, _ in cards)
    aces = sum(1 for rank, _ in cards if rank == "A")
    while total > 21 and aces:   # an ace drops from 11 to 1 if needed
        total -= 10
        aces -= 1
    return total


def is_blackjack(cards):
    return len(cards) == 2 and hand_value(cards) == 21


def show_cards(cards, hide_second=False):
    if hide_second:
        rank, suit = cards[0]
        return f"`{rank}{suit}` `??`"
    return " ".join(f"`{rank}{suit}`" for rank, suit in cards)


def outcome(player_cards, dealer_cards):
    """Returns 'win', 'push' or 'loss' for the player against the dealer."""
    pv, dv = hand_value(player_cards), hand_value(dealer_cards)
    if pv > 21:
        return "loss"
    if dv > 21:
        return "win"
    player = (pv, is_blackjack(player_cards))   # a natural beats a normal 21
    dealer = (dv, is_blackjack(dealer_cards))
    if player > dealer:
        return "win"
    if player == dealer:
        return "push"
    return "loss"


class Table:
    """The deck and dealer hand shared by both players in one duel."""
    def __init__(self):
        self.deck = new_deck()
        self.dealer = []

    def draw(self):
        if not self.deck:
            self.deck = new_deck()
        return self.deck.pop()


class Seat:
    """One player's blackjack game."""
    def __init__(self, member):
        self.member = member
        self.cards = []
        self.done = False
        self.note = ""
        self.message = None


# ---------- Embeds ----------

COLOURS = {
    "win": discord.Colour.green(),
    "push": discord.Colour.light_grey(),
    "loss": discord.Colour.red(),
}


def render(seat, table, reveal=False, verdict=None, result=None):
    embed = discord.Embed(
        title=f"Blackjack: {seat.member.display_name}",
        colour=COLOURS.get(result, discord.Colour.blurple()),
    )
    embed.add_field(
        name=f"Your hand ({hand_value(seat.cards)})",
        value=show_cards(seat.cards),
        inline=False,
    )
    if reveal:
        embed.add_field(
            name=f"Dealer ({hand_value(table.dealer)})",
            value=show_cards(table.dealer),
            inline=False,
        )
    else:
        embed.add_field(
            name=f"Dealer (showing {card_value(table.dealer[0][0])})",
            value=show_cards(table.dealer, hide_second=True),
            inline=False,
        )

    if verdict:
        embed.add_field(name="Result", value=verdict, inline=False)
    elif seat.done:
        embed.add_field(
            name="Status",
            value=seat.note or "Standing. Waiting for the other player...",
            inline=False,
        )
    else:
        embed.description = "🇭 Hit    🇸 Stand    🇩 Double (first move only)"

    embed.set_footer(text=f"Only {seat.member.display_name} can play this hand")
    return embed


def invite_embed(challenger, opponent, ratings, previews, status=None):
    embed = discord.Embed(title="♠️ Blackjack Duel", colour=discord.Colour.gold())
    embed.description = status or (
        f"{challenger.mention} challenges {opponent.mention}!\n\n"
        f"{opponent.mention}, react ✅ to accept or ❌ to decline. "
        f"This expires in {INVITE_TIMEOUT} seconds."
    )
    for member, rating, p in zip((challenger, opponent), ratings, previews):
        embed.add_field(
            name=f"{member.display_name} ({rating} Elo)",
            value=(
                f"Win: **{p['win']:+d}**\n"
                f"Draw: **{p['draw']:+d}**\n"
                f"Loss: **{p['loss']:+d}**"
            ),
            inline=True,
        )
    embed.add_field(
        name="Rules",
        value=(
            "Beat the dealer to win. If you both beat the dealer, or both "
            "fail to, it's a draw. A tie with the dealer doesn't count as beating it."
        ),
        inline=False,
    )
    return embed


# ---------- Discord helpers ----------

async def try_remove(message, emoji, user_id):
    """Remove someone's reaction. Needs the Manage Messages permission."""
    try:
        await message.remove_reaction(emoji, discord.Object(id=user_id))
    except discord.HTTPException:
        pass


async def try_clear(message):
    try:
        await message.clear_reactions()
    except discord.HTTPException:
        pass


# ---------- Gameplay ----------

async def play_seat(bot, table, seat):
    """Runs one player's hand until they stand, bust, double or time out."""
    loop = asyncio.get_running_loop()

    if is_blackjack(seat.cards):
        seat.done = True
        seat.note = "🃏 Blackjack! Standing automatically."

    deadline = loop.time() + TURN_TIMEOUT

    while not seat.done:
        try:
            payload = await bot.wait_for(
                "raw_reaction_add",
                timeout=max(deadline - loop.time(), 0.1),
                check=lambda p: p.message_id == seat.message.id
                and p.user_id != bot.user.id,
            )
        except asyncio.TimeoutError:
            seat.done = True
            seat.note = "⌛ Timed out, so you stand automatically."
            break

        emoji = str(payload.emoji)
        await try_remove(seat.message, payload.emoji, payload.user_id)

        if payload.user_id != seat.member.id:
            continue  # someone else tried to play this hand: ignore it

        if emoji == HIT:
            seat.cards.append(table.draw())
        elif emoji == STAND:
            seat.done = True
        elif emoji == DOUBLE and len(seat.cards) == 2:
            seat.cards.append(table.draw())
            seat.done = True
            seat.note = "Doubled down: one card, then stand."
        else:
            continue  # not a valid move right now

        value = hand_value(seat.cards)
        if value > 21:
            seat.done = True
            seat.note = "💥 Bust!"
        elif value == 21 and not seat.done:
            seat.done = True
            seat.note = "21! Standing automatically."

        deadline = loop.time() + TURN_TIMEOUT
        if not seat.done:
            await seat.message.edit(embed=render(seat, table))

    await try_clear(seat.message)
    await seat.message.edit(embed=render(seat, table))


def dealer_play(table, seats):
    if all(hand_value(s.cards) > 21 for s in seats):
        return  # everyone busted, the dealer doesn't need to draw
    while hand_value(table.dealer) < 17:   # dealer stands on all 17s
        table.dealer.append(table.draw())


def describe(result, cards):
    if hand_value(cards) > 21:
        return "💥 Busted"
    return {
        "win": "🏆 Beat the dealer",
        "push": "🤝 Tied with the dealer",
        "loss": "💀 Lost to the dealer",
    }[result]


async def run_duel(bot, channel, guild_id, players, ratings, previews):
    table = Table()
    seats = [Seat(p) for p in players]
    for seat in seats:
        seat.cards = [table.draw(), table.draw()]
    table.dealer = [table.draw(), table.draw()]

    # One game message per player
    for seat in seats:
        seat.message = await channel.send(embed=render(seat, table))
        for emoji in (HIT, STAND, DOUBLE):
            await seat.message.add_reaction(emoji)

    # Both players play at the same time
    await asyncio.gather(*(play_seat(bot, table, seat) for seat in seats))

    dealer_play(table, seats)
    results = [outcome(s.cards, table.dealer) for s in seats]
    beat = [r == "win" for r in results]

    if beat[0] and not beat[1]:
        duel = ["win", "loss"]
    elif beat[1] and not beat[0]:
        duel = ["loss", "win"]
    else:
        duel = ["draw", "draw"]

    # Reveal the dealer and show each player's result
    for seat, result in zip(seats, results):
        await seat.message.edit(
            embed=render(
                seat, table, reveal=True,
                verdict=describe(result, seat.cards), result=result,
            )
        )

    # Update Elo
    summary = discord.Embed(colour=discord.Colour.gold())
    if duel == ["draw", "draw"]:
        summary.title = "🤝 It's a draw!"
    else:
        winner = players[duel.index("win")]
        summary.title = f"🏆 {winner.display_name} wins the duel!"
    summary.description = f"{players[0].mention} vs {players[1].mention}"

    for member, outcome_name, old, preview in zip(players, duel, ratings, previews):
        delta = preview[outcome_name]
        new = elo.record_result(guild_id, member.id, delta, outcome_name)
        summary.add_field(
            name=member.display_name,
            value=f"{old} → **{new}** ({delta:+d})",
            inline=True,
        )
    await channel.send(embed=summary)


# ---------- Commands ----------

def setup(bot):
    elo.init_db()

    @bot.tree.command(name="bjduel", description="Challenge someone to a blackjack duel for Elo")
    @app_commands.describe(opponent="The player you want to duel")
    @app_commands.guild_only()
    async def bjduel(interaction: discord.Interaction, opponent: discord.Member):
        challenger = interaction.user
        gid = interaction.guild_id

        if opponent.id == challenger.id:
            await interaction.response.send_message("You can't duel yourself.", ephemeral=True)
            return
        if opponent.bot:
            await interaction.response.send_message("You can't duel a bot.", ephemeral=True)
            return

        keys = {(gid, challenger.id), (gid, opponent.id)}
        if keys & busy:
            await interaction.response.send_message(
                "One of you is already in a duel.", ephemeral=True
            )
            return
        busy.update(keys)

        try:
            ratings = [elo.get_rating(gid, challenger.id), elo.get_rating(gid, opponent.id)]
            previews = [
                elo.preview_changes(ratings[0], ratings[1]),
                elo.preview_changes(ratings[1], ratings[0]),
            ]

            await interaction.response.send_message(
                content=opponent.mention,   # a mention in normal text pings them
                embed=invite_embed(challenger, opponent, ratings, previews),
            )
            msg = await interaction.original_response()
            await msg.add_reaction(ACCEPT)
            await msg.add_reaction(DECLINE)

            def check(payload):
                if payload.message_id != msg.id:
                    return False
                emoji = str(payload.emoji)
                if payload.user_id == opponent.id:
                    return emoji in (ACCEPT, DECLINE)
                if payload.user_id == challenger.id:
                    return emoji == DECLINE   # the challenger can cancel
                return False

            try:
                payload = await bot.wait_for(
                    "raw_reaction_add", timeout=INVITE_TIMEOUT, check=check
                )
            except asyncio.TimeoutError:
                await msg.edit(
                    content=None,
                    embed=invite_embed(challenger, opponent, ratings, previews,
                                       status="⌛ Challenge expired."),
                )
                await try_clear(msg)
                return

            if str(payload.emoji) == DECLINE:
                who = "declined" if payload.user_id == opponent.id else "cancelled"
                await msg.edit(
                    content=None,
                    embed=invite_embed(challenger, opponent, ratings, previews,
                                       status=f"❌ Challenge {who}."),
                )
                await try_clear(msg)
                return

            await msg.edit(
                content=None,
                embed=invite_embed(challenger, opponent, ratings, previews,
                                   status="✅ Challenge accepted! Good luck."),
            )
            await try_clear(msg)

            await run_duel(
                bot, msg.channel, gid, [challenger, opponent], ratings, previews
            )

        except discord.Forbidden:
            try:
                await interaction.channel.send(
                    "I'm missing permissions here. I need Send Messages, Embed Links, "
                    "Add Reactions, Read Message History and Manage Messages."
                )
            except discord.HTTPException:
                pass
        finally:
            busy.difference_update(keys)

    @bot.tree.command(name="eloleaderboard", description="Show this server's blackjack Elo leaderboard")
    @app_commands.guild_only()
    async def eloleaderboard(interaction: discord.Interaction):
        rows = elo.top(interaction.guild_id, 10)
        if not rows:
            await interaction.response.send_message(
                "Nobody has played yet. Start a game with `/bjduel`!"
            )
            return

        medals = ["🥇", "🥈", "🥉"]
        lines = []
        for i, row in enumerate(rows):
            place = medals[i] if i < 3 else f"`{i + 1}.`"
            lines.append(
                f"{place} <@{row['user_id']}> — **{row['rating']}** "
                f"({row['wins']}W {row['draws']}D {row['losses']}L)"
            )

        embed = discord.Embed(
            title="♠️ Blackjack Elo Leaderboard",
            description="\n".join(lines),
            colour=discord.Colour.gold(),
        )
        await interaction.response.send_message(embed=embed)
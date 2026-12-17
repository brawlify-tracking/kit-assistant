"""Configurable private ticket panels for Discord servers."""

from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

import discord
from discord.ext import commands

_SETTINGS_PATH = Path(__file__).with_name("ticket_settings.json")
_MAX_OPTIONS = 25
_TICKET_OWNER = re.compile(r"(?:^|;)ticket_owner=(\d+)(?:;|$)")
_TICKET_STATUS = re.compile(r"(?:^|;)ticket_status=(open|closed)(?:;|$)")


@dataclass(frozen=True)
class TicketConfig:
    category_id: int
    staff_role_id: int
    options: tuple[str, ...]


class TicketManager:
    def __init__(self, path: Path = _SETTINGS_PATH) -> None:
        self._path = path
        self._configs = self._read_configs()

    def get_config(self, guild_id: int) -> TicketConfig | None:
        return self._configs.get(guild_id)

    def configs(self) -> list[tuple[int, TicketConfig]]:
        return list(self._configs.items())

    def set_config(self, guild_id: int, config: TicketConfig) -> None:
        self._validate_options(config.options)
        updated = {**self._configs, guild_id: config}
        content = json.dumps(
            {
                str(saved_guild_id): {
                    "category_id": saved.category_id,
                    "staff_role_id": saved.staff_role_id,
                    "options": list(saved.options),
                }
                for saved_guild_id, saved in updated.items()
            },
            indent=2,
            ensure_ascii=False,
        ) + "\n"
        temporary_path = self._path.with_suffix(".tmp")
        temporary_path.write_text(content, encoding="utf-8")
        temporary_path.replace(self._path)
        self._configs = updated

    @staticmethod
    def _validate_options(options: tuple[str, ...]) -> None:
        if not 1 <= len(options) <= _MAX_OPTIONS:
            raise ValueError("Le menu doit contenir de 1 à 25 options.")
        if any(not option.strip() or len(option) > 100 for option in options):
            raise ValueError("Chaque option doit contenir de 1 à 100 caractères.")
        if len({option.casefold() for option in options}) != len(options):
            raise ValueError("Les noms des options doivent être uniques.")

    def _read_configs(self) -> dict[int, TicketConfig]:
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        except (OSError, json.JSONDecodeError) as error:
            raise RuntimeError(
                f"Impossible de lire le fichier {self._path.name}."
            ) from error

        if not isinstance(raw, dict):
            raise RuntimeError(
                f"Le contenu de {self._path.name} doit être un objet JSON."
            )

        configs: dict[int, TicketConfig] = {}
        for guild_id, value in raw.items():
            if (
                not guild_id.isdecimal()
                or not isinstance(value, dict)
                or not _positive_id(value.get("category_id"))
                or not _positive_id(value.get("staff_role_id"))
                or not isinstance(value.get("options"), list)
                or any(not isinstance(option, str) for option in value["options"])
            ):
                raise RuntimeError(
                    f"Une configuration est invalide dans {self._path.name}."
                )

            options = tuple(option.strip() for option in value["options"])
            try:
                self._validate_options(options)
            except ValueError as error:
                raise RuntimeError(
                    f"Une liste d'options est invalide dans {self._path.name}."
                ) from error

            configs[int(guild_id)] = TicketConfig(
                category_id=value["category_id"],
                staff_role_id=value["staff_role_id"],
                options=options,
            )
        return configs


def _positive_id(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _ticket_owner_id(topic: str | None) -> int | None:
    if not topic:
        return None
    match = _TICKET_OWNER.search(topic)
    return int(match.group(1)) if match else None


def _ticket_is_open(topic: str | None) -> bool:
    if not topic:
        return False
    match = _TICKET_STATUS.search(topic)
    return match is not None and match.group(1) == "open"


def _slug(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value)
    ascii_value = normalized.encode("ascii", "ignore").decode("ascii").lower()
    return re.sub(r"[^a-z0-9]+", "-", ascii_value).strip("-") or "ticket"


def ticket_panel_embed(options: tuple[str, ...]) -> discord.Embed:
    embed = discord.Embed(
        title="Ouvrir un ticket",
        description=(
            "Choisis le type de demande dans le menu ci-dessous. "
            "Un salon privé sera créé pour toi et le staff."
        ),
        color=discord.Color(0x5865F2),
    )
    embed.add_field(
        name="Options disponibles",
        value="\n".join(f"• {option}" for option in options),
        inline=False,
    )
    return embed


class TicketSelect(discord.ui.Select):
    def __init__(self, manager: TicketManager, guild_id: int) -> None:
        config = manager.get_config(guild_id)
        options = [
            discord.SelectOption(label=option, value=option)
            for option in (config.options if config else ())
        ]
        super().__init__(
            placeholder="Choisis le type de ticket",
            min_values=1,
            max_values=1,
            options=options,
            custom_id=f"tickets:create:{guild_id}",
        )
        self.manager = manager
        self.guild_id = guild_id

    async def callback(self, interaction: discord.Interaction) -> None:
        guild = interaction.guild
        member = interaction.user
        config = self.manager.get_config(self.guild_id)
        if (
            guild is None
            or guild.id != self.guild_id
            or not isinstance(member, discord.Member)
            or config is None
            or not self.values
            or self.values[0] not in config.options
        ):
            await interaction.response.send_message(
                "Ce menu n'est plus valide. Demande au staff de republier le panneau.",
                ephemeral=True,
            )
            return

        category = guild.get_channel(config.category_id)
        staff_role = guild.get_role(config.staff_role_id)
        bot_member = guild.me
        if not isinstance(category, discord.CategoryChannel) or staff_role is None:
            await interaction.response.send_message(
                "La catégorie ou le rôle du staff configuré n'existe plus.",
                ephemeral=True,
            )
            return
        if bot_member is None or not category.permissions_for(bot_member).manage_channels:
            await interaction.response.send_message(
                "Le bot doit avoir la permission « Gérer les salons » "
                "dans la catégorie des tickets.",
                ephemeral=True,
            )
            return

        existing = next(
            (
                channel
                for channel in guild.text_channels
                if _ticket_owner_id(channel.topic) == member.id
                and _ticket_is_open(channel.topic)
            ),
            None,
        )
        if existing is not None:
            await interaction.response.send_message(
                f"Tu as déjà un ticket ouvert : {existing.mention}.",
                ephemeral=True,
                allowed_mentions=discord.AllowedMentions.none(),
            )
            return

        option = self.values[0]
        name = f"{_slug(option)}-{member.id}"[:100]
        topic = (
            f"ticket_owner={member.id};ticket_status=open;"
            f"ticket_type={_slug(option)}"
        )
        read_send = discord.PermissionOverwrite(
            view_channel=True,
            send_messages=True,
            read_message_history=True,
            attach_files=True,
            embed_links=True,
        )
        overwrites = {
            guild.default_role: discord.PermissionOverwrite(view_channel=False),
            member: read_send,
            staff_role: read_send,
            bot_member: discord.PermissionOverwrite(
                view_channel=True,
                send_messages=True,
                read_message_history=True,
                manage_channels=True,
                manage_messages=True,
                embed_links=True,
            ),
        }

        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            ticket = await guild.create_text_channel(
                name=name,
                category=category,
                overwrites=overwrites,
                topic=topic,
                reason=f"Ticket « {option} » ouvert par {member}",
            )
        except discord.Forbidden:
            await interaction.followup.send(
                "Je ne peux pas créer le ticket. Vérifie mes permissions "
                "« Gérer les salons » et la catégorie choisie.",
                ephemeral=True,
            )
            return
        except discord.HTTPException:
            await interaction.followup.send(
                "Discord n'a pas pu créer le ticket. Réessaie dans un instant.",
                ephemeral=True,
            )
            return

        welcome = discord.Embed(
            title=f"Ticket — {option}",
            description=(
                f"Bonjour {member.mention}, décris ta demande ici. "
                "Un membre du staff te répondra dès que possible.\n\n"
                "Utilise le bouton ci-dessous pour fermer le ticket. "
                "La fermeture conserve l'historique."
            ),
            color=discord.Color(0x5865F2),
        )
        try:
            await ticket.send(
                content=member.mention,
                embed=welcome,
                view=TicketCloseView(self.manager),
                allowed_mentions=discord.AllowedMentions.none(),
            )
        except discord.HTTPException:
            try:
                await ticket.delete(reason="Nettoyage d'un ticket créé sans message d'accueil")
            except discord.HTTPException:
                pass
            await interaction.followup.send(
                "Le ticket a été créé, mais le bot n'a pas pu y envoyer le message "
                "d'accueil. Vérifie ses permissions dans la catégorie.",
                ephemeral=True,
            )
            return
        
        welcome = discord.Embed(
            title=f"Ticket — {option}",
            description=(
                f"Bonjour {member.mention}, décris ta demande ici. "
                "Un membre du staff te répondra dès que possible.\n\n"
                "Utilise le bouton ci-dessous pour supprimer le ticket."
            ),
            color=discord.Color(0x5865F2),
        )

        await ticket.send(
            content=member.mention,
            embed=welcome,
            view=TicketCloseView(self.manager),
            allowed_mentions=discord.AllowedMentions.none(),
        )
        await interaction.followup.send(
            f"Ton ticket est prêt : {ticket.mention}.",
            ephemeral=True,
            allowed_mentions=discord.AllowedMentions.none(),
        )


class TicketPanelView(discord.ui.View):
    def __init__(self, manager: TicketManager, guild_id: int) -> None:
        super().__init__(timeout=None)
        self.add_item(TicketSelect(manager, guild_id))


class TicketCloseButton(discord.ui.Button):
    def __init__(self, manager: TicketManager, disabled: bool = False) -> None:
        super().__init__(
            label="Fermer le ticket",
            style=discord.ButtonStyle.danger,
            custom_id="tickets:close",
            disabled=disabled,
        )
        self.manager = manager

    async def callback(self, interaction: discord.Interaction) -> None:
        guild = interaction.guild
        channel = interaction.channel
        member = interaction.user
        if (
            guild is None
            or not isinstance(channel, discord.TextChannel)
            or not isinstance(member, discord.Member)
        ):
            await interaction.response.send_message(
                "Ce bouton doit être utilisé dans un salon de ticket du serveur.",
                ephemeral=True,
            )
            return

        topic = channel.topic
        owner_id = _ticket_owner_id(topic)
        if owner_id is None or not _ticket_is_open(topic):
            await interaction.response.send_message(
                "Ce ticket est déjà fermé ou n'est pas reconnu.",
                ephemeral=True,
            )
            return

        config = self.manager.get_config(guild.id)
        is_staff = (
            config is not None
            and any(role.id == config.staff_role_id for role in member.roles)
        )
        if (
            member.id != owner_id
            and not is_staff
            and not member.guild_permissions.administrator
        ):
            await interaction.response.send_message(
                "Seul l'auteur du ticket, le staff ou un administrateur peut le fermer.",
                ephemeral=True,
            )
            return

        bot_member = guild.me
        if (
            bot_member is None
            or not channel.permissions_for(bot_member).manage_channels
        ):
            await interaction.response.send_message(
                "Le bot doit avoir la permission « Gérer les salons » pour fermer ce ticket.",
                ephemeral=True,
            )
            return

        await interaction.response.defer(ephemeral=True, thinking=True)

        try:
            await channel.delete(
                reason="Ticket fermé par son auteur ou le staff"
            )
        except discord.Forbidden:
            await interaction.followup.send(
                "Je n'ai pas la permission de supprimer ce ticket.",
                ephemeral=True,
            )
            return
        except discord.HTTPException:
            await interaction.followup.send(
                "Impossible de supprimer le ticket. Réessaie.",
                ephemeral=True,
            )
            return


class TicketCloseView(discord.ui.View):
    def __init__(self, manager: TicketManager, disabled: bool = False) -> None:
        super().__init__(timeout=None)
        self.add_item(TicketCloseButton(manager, disabled=disabled))


def register_saved_ticket_views(
    bot: commands.Bot,
    manager: TicketManager,
) -> None:
    bot.add_view(TicketCloseView(manager))
    for guild_id, _config in manager.configs():
        bot.add_view(TicketPanelView(manager, guild_id))

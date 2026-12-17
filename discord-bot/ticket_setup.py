"""Interactive administrator wizard for configuring ticket panels."""

from __future__ import annotations

import re

import discord

from tickets import (
    TicketConfig,
    TicketManager,
    TicketPanelView,
    ticket_panel_embed,
)


class TicketCategorySelect(discord.ui.ChannelSelect):
    def __init__(self, setup: TicketSetupView) -> None:
        current_category = (
            setup.guild.get_channel(setup.category_id)
            if setup.category_id is not None
            else None
        )
        defaults = (
            [
                discord.SelectDefaultValue(
                    id=setup.category_id,
                    type=discord.SelectDefaultValueType.channel,
                )
            ]
            if isinstance(current_category, discord.CategoryChannel)
            else []
        )
        super().__init__(
            channel_types=[discord.ChannelType.category],
            placeholder="1/3 — Choisir la catégorie des tickets",
            min_values=1,
            max_values=1,
            default_values=defaults,
            row=0,
        )
        self.setup = setup

    async def callback(self, interaction: discord.Interaction) -> None:
        if not self.values:
            await interaction.response.send_message(
                "Choisis une catégorie Discord.",
                ephemeral=True,
            )
            return
        category = self.values[0]
        if not isinstance(category, discord.CategoryChannel):
            await interaction.response.send_message(
                "Choisis une catégorie Discord.",
                ephemeral=True,
            )
            return
        self.setup.category_id = category.id
        await interaction.response.edit_message(
            embed=self.setup.build_embed(),
            view=self.setup,
            allowed_mentions=discord.AllowedMentions.none(),
        )


class TicketStaffRoleSelect(discord.ui.RoleSelect):
    def __init__(self, setup: TicketSetupView) -> None:
        current_role = (
            setup.guild.get_role(setup.staff_role_id)
            if setup.staff_role_id is not None
            else None
        )
        defaults = (
            [
                discord.SelectDefaultValue(
                    id=setup.staff_role_id,
                    type=discord.SelectDefaultValueType.role,
                )
            ]
            if current_role is not None
            else []
        )
        super().__init__(
            placeholder="2/3 — Choisir le rôle du staff",
            min_values=1,
            max_values=1,
            default_values=defaults,
            row=1,
        )
        self.setup = setup

    async def callback(self, interaction: discord.Interaction) -> None:
        if not self.values:
            await interaction.response.send_message(
                "Choisis le rôle qui doit voir les tickets.",
                ephemeral=True,
            )
            return
        role = self.values[0]
        if role.is_default() or role.managed:
            await interaction.response.send_message(
                "Choisis un rôle de staff normal, pas un rôle géré.",
                ephemeral=True,
            )
            return
        self.setup.staff_role_id = role.id
        await interaction.response.edit_message(
            embed=self.setup.build_embed(),
            view=self.setup,
            allowed_mentions=discord.AllowedMentions.none(),
        )


class TicketOptionsModal(discord.ui.Modal, title="Options de tickets"):
    def __init__(self, setup: TicketSetupView) -> None:
        super().__init__(timeout=300)
        self.setup = setup
        self.option_input = discord.ui.TextInput(
            label="Une option par ligne (25 maximum)",
            style=discord.TextStyle.paragraph,
            placeholder="Commande / paiement\nSupport général\nAutre demande",
            default="\n".join(setup.options),
            max_length=4000,
        )
        self.add_item(self.option_input)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        if (
            interaction.guild_id != self.setup.guild_id
            or not isinstance(interaction.user, discord.Member)
            or not interaction.user.guild_permissions.administrator
        ):
            await interaction.response.send_message(
                "Seuls les administrateurs peuvent modifier les options.",
                ephemeral=True,
            )
            return

        options = tuple(
            re.sub(r"\s+", " ", line.strip())
            for line in str(self.option_input.value).splitlines()
            if line.strip()
        )
        try:
            self.setup.manager._validate_options(options)
        except ValueError as error:
            await interaction.response.send_message(str(error), ephemeral=True)
            return

        self.setup.options = list(options)
        await interaction.response.send_message(
            f"{len(options)} option(s) enregistrée(s) dans le setup.",
            ephemeral=True,
        )
        if self.setup.message is not None:
            try:
                await self.setup.message.edit(
                    embed=self.setup.build_embed(),
                    view=self.setup,
                    allowed_mentions=discord.AllowedMentions.none(),
                )
            except discord.HTTPException:
                pass


class TicketOptionsButton(discord.ui.Button):
    def __init__(self, setup: TicketSetupView) -> None:
        super().__init__(
            label="Modifier les options",
            style=discord.ButtonStyle.secondary,
            row=2,
        )
        self.setup = setup

    async def callback(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_modal(TicketOptionsModal(self.setup))


class TicketPublishButton(discord.ui.Button):
    def __init__(self, setup: TicketSetupView) -> None:
        super().__init__(
            label="Publier le menu",
            style=discord.ButtonStyle.success,
            row=2,
        )
        self.setup = setup

    async def callback(self, interaction: discord.Interaction) -> None:
        await self.setup.publish(interaction)


class TicketSetupView(discord.ui.View):
    def __init__(
        self,
        manager: TicketManager,
        guild: discord.Guild,
        panel_channel: discord.abc.Messageable,
        config: TicketConfig | None = None,
    ) -> None:
        super().__init__(timeout=900)
        self.manager = manager
        self.guild = guild
        self.guild_id = guild.id
        self.panel_channel = panel_channel
        self.category_id = config.category_id if config else None
        self.staff_role_id = config.staff_role_id if config else None
        self.options = list(config.options if config else ("Commande / paiement",))
        self.message: discord.Message | None = None
        self.publishing = False
        self.add_item(TicketCategorySelect(self))
        self.add_item(TicketStaffRoleSelect(self))
        self.add_item(TicketOptionsButton(self))
        self.add_item(TicketPublishButton(self))

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        member = interaction.user
        if (
            interaction.guild_id != self.guild_id
            or not isinstance(member, discord.Member)
            or not member.guild_permissions.administrator
        ):
            await interaction.response.send_message(
                "Seuls les administrateurs de ce serveur peuvent utiliser ce setup.",
                ephemeral=True,
            )
            return False
        return True

    def build_embed(self) -> discord.Embed:
        category = (
            self.guild.get_channel(self.category_id)
            if self.category_id is not None
            else None
        )
        staff_role = (
            self.guild.get_role(self.staff_role_id)
            if self.staff_role_id is not None
            else None
        )
        embed = discord.Embed(
            title="Configuration guidée des tickets",
            description=(
                "1. Choisis une catégorie.\n"
                "2. Choisis le rôle du staff.\n"
                "3. Modifie les options si besoin, puis publie le menu."
            ),
            color=discord.Color(0x5865F2),
        )
        embed.add_field(
            name="Catégorie",
            value=(
                category.name
                if isinstance(category, discord.CategoryChannel)
                else "À choisir"
            ),
            inline=True,
        )
        embed.add_field(
            name="Rôle du staff",
            value=staff_role.name if staff_role is not None else "À choisir",
            inline=True,
        )
        preview = "\n".join(f"• {option}" for option in self.options[:8])
        if len(self.options) > 8:
            preview += f"\n… et {len(self.options) - 8} autre(s)"
        embed.add_field(
            name=f"Options ({len(self.options)})",
            value=preview or "Aucune option",
            inline=False,
        )
        embed.set_footer(
            text="Le premier choix est prérempli : Commande / paiement"
        )
        return embed

    async def publish(self, interaction: discord.Interaction) -> None:
        if self.publishing:
            await interaction.response.send_message(
                "La publication est déjà en cours.",
                ephemeral=True,
            )
            return

        category = (
            self.guild.get_channel(self.category_id)
            if self.category_id is not None
            else None
        )
        staff_role = (
            self.guild.get_role(self.staff_role_id)
            if self.staff_role_id is not None
            else None
        )
        if not isinstance(category, discord.CategoryChannel):
            await interaction.response.send_message(
                "Choisis d'abord une catégorie.",
                ephemeral=True,
            )
            return
        if staff_role is None:
            await interaction.response.send_message(
                "Choisis d'abord le rôle du staff.",
                ephemeral=True,
            )
            return
        if staff_role.is_default() or staff_role.managed:
            await interaction.response.send_message(
                "Choisis un rôle de staff normal, pas un rôle géré.",
                ephemeral=True,
            )
            return

        bot_member = self.guild.me
        category_permissions = (
            category.permissions_for(bot_member) if bot_member else None
        )
        if (
            category_permissions is None
            or not category_permissions.manage_channels
        ):
            await interaction.response.send_message(
                "Le bot doit avoir « Gérer les salons » dans cette catégorie.",
                ephemeral=True,
            )
            return

        config = TicketConfig(
            category_id=category.id,
            staff_role_id=staff_role.id,
            options=tuple(self.options),
        )
        try:
            self.manager.set_config(self.guild_id, config)
        except (OSError, ValueError):
            await interaction.response.send_message(
                "Je n'ai pas pu enregistrer le setup. Vérifie les options.",
                ephemeral=True,
            )
            return

        self.publishing = True
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            panel_message = await self.panel_channel.send(
                embed=ticket_panel_embed(config.options),
                view=TicketPanelView(self.manager, self.guild_id),
                allowed_mentions=discord.AllowedMentions.none(),
            )
        except discord.HTTPException:
            self.publishing = False
            await interaction.followup.send(
                "Le setup est enregistré, mais je n'ai pas pu publier le menu. "
                "Vérifie mes permissions dans ce salon.",
                ephemeral=True,
            )
            return

        await interaction.followup.send(
            f"Menu publié dans {panel_message.channel.mention}.",
            ephemeral=True,
            allowed_mentions=discord.AllowedMentions.none(),
        )
        if self.message is not None:
            try:
                await self.message.edit(
                    content="Setup terminé. Le menu des tickets est publié.",
                    embed=None,
                    view=None,
                    allowed_mentions=discord.AllowedMentions.none(),
                )
            except discord.HTTPException:
                pass
        self.stop()

    async def on_timeout(self) -> None:
        if self.message is not None:
            try:
                await self.message.edit(view=None)
            except discord.HTTPException:
                pass

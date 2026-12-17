"""Account listing panel for !accadd."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

import discord

_DATA_PATH = Path(__file__).with_name("products.json")


def _load() -> list[dict]:
    try:
        data = json.loads(_DATA_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except (OSError, json.JSONDecodeError):
        return []


def _save(items: list[dict]) -> None:
    _DATA_PATH.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")


def _valid_image_url(value: str) -> bool:
    parsed = urlparse(value)
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


def _image_urls(item: dict) -> list[str]:
    # Accept both the original single-image format and the newer multi-line format.
    raw = item.get("images") or ([item["image"]] if item.get("image") else [])
    return [url for url in raw if isinstance(url, str) and _valid_image_url(url)]


def _product_embeds(item: dict, sold: bool = False) -> list[discord.Embed]:
    account_id = str(item.get("account_id") or item.get("id") or "inconnu")
    description = str(item.get("description") or "")
    if sold:
        description = f"Account **{account_id}** sold.\\n\\n{description}"

    embed = discord.Embed(
        title="Sold" if sold else f"New Account {account_id}",
        description=description,
        color=discord.Color.red() if sold else discord.Color(0x242429),
    )
    embed.add_field(name="Name", value=str(item.get("name") or "Account"), inline=False)
    embed.add_field(name="💵 Price", value=str(item.get("price") or "N/A"), inline=False)

    stats = str(item.get("stats") or "").strip()
    if stats:
        embed.add_field(name="Account stats", value=stats[:1024], inline=False)

    seller_id = item.get("seller_id")
    seller_label = f"<@{seller_id}>" if seller_id else "Vendeur"
    embed.add_field(name="PING", value=seller_label, inline=False)

    created_at = item.get("created_at")
    footer = "FastToken"
    if created_at:
        try:
            date = datetime.fromisoformat(created_at)
            footer += " • " + date.strftime("%d/%m/%Y à %H:%M")
        except (TypeError, ValueError):
            pass
    embed.set_footer(text=footer)

    embeds = [embed]
    for url in _image_urls(item):
        image_embed = discord.Embed(color=embed.color)
        image_embed.set_image(url=url)
        embeds.append(image_embed)
    return embeds


class ProductModal(discord.ui.Modal, title="Créer une annonce"):
    name = discord.ui.TextInput(label="Nom du compte", placeholder="Ex : Smurf 31k", max_length=100)
    description = discord.ui.TextInput(
        label="Description", style=discord.TextStyle.paragraph,
        placeholder="Description du compte...", max_length=1200,
    )
    price = discord.ui.TextInput(label="Price", placeholder="Ex : 65€", max_length=50)
    stats = discord.ui.TextInput(
        label="Statistiques (facultatif)", style=discord.TextStyle.paragraph,
        placeholder="🏆 Trophies : 31000\\n🧪 Buffies : N/A\\n🌟 P11 : 40\\n...",
        required=False, max_length=900,
    )
    images = discord.ui.TextInput(
        label="Images (URL, une par ligne)", style=discord.TextStyle.paragraph,
        placeholder="https://image1.png\\nhttps://image2.png",
        required=False, max_length=1500,
    )

    def __init__(self, owner_id: int):
        super().__init__(timeout=300)
        self.owner_id = owner_id

    async def on_submit(self, interaction: discord.Interaction) -> None:
        image_urls = [line.strip() for line in str(self.images.value).splitlines() if line.strip()]
        invalid = [url for url in image_urls if not _valid_image_url(url)]
        if invalid:
            await interaction.response.send_message(
                "Chaque image doit être une URL valide commençant par http:// ou https://.",
                ephemeral=True,
            )
            return

        if len(image_urls) > 9:
            await interaction.response.send_message("Tu peux ajouter jusqu’à 9 images maximum.", ephemeral=True)
            return

        account_id = str(interaction.id)
        item = {
            "id": account_id,
            "account_id": account_id,
            "guild_id": interaction.guild_id,
            "channel_id": interaction.channel_id,
            "seller_id": self.owner_id,
            "name": str(self.name.value).strip(),
            "description": str(self.description.value).strip(),
            "price": str(self.price.value).strip(),
            "stats": str(self.stats.value).strip(),
            "images": image_urls,
            "sold": False,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        try:
            msg = await interaction.channel.send(
                embeds=_product_embeds(item),
                view=ProductView(item["id"], self.owner_id),
                allowed_mentions=discord.AllowedMentions.none(),
            )
            item["message_id"] = msg.id
            items = _load()
            items.append(item)
            _save(items)
        except (discord.HTTPException, OSError):
            await interaction.response.send_message(
                "Impossible de publier ou d'enregistrer l'annonce. Vérifie les permissions du bot.",
                ephemeral=True,
            )
            return

        await interaction.response.send_message("✅ Ton annonce a été publiée !", ephemeral=True)


class ProductCreateView(discord.ui.View):
    def __init__(self, owner_id: int):
        super().__init__(timeout=300)
        self.owner_id = owner_id

    @discord.ui.button(label="Créer une annonce", style=discord.ButtonStyle.primary, emoji="📝")
    async def create(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.owner_id:
            await interaction.response.send_message(
                "Seul l'auteur de la commande peut utiliser ce panel.", ephemeral=True
            )
            return
        await interaction.response.send_modal(ProductModal(self.owner_id))


class ProductView(discord.ui.View):
    def __init__(self, product_id: str, seller_id: int):
        super().__init__(timeout=None)
        self.product_id = product_id
        self.seller_id = seller_id
        self.buy.custom_id = f"product:buy:{product_id}"
        self.sold.custom_id = f"product:sold:{product_id}"

    @discord.ui.button(label="Buy Now", style=discord.ButtonStyle.success, emoji="🛒")
    async def buy(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_message(
            f"Pour acheter ce compte, contacte le vendeur : <@{self.seller_id}>.",
            ephemeral=True,
            allowed_mentions=discord.AllowedMentions.none(),
        )

    @discord.ui.button(label="Sold", style=discord.ButtonStyle.secondary, emoji="🏷️")
    async def sold(self, interaction: discord.Interaction, button: discord.ui.Button):
        member = interaction.user
        is_admin = isinstance(member, discord.Member) and (
            member.guild_permissions.administrator or member.guild_permissions.manage_messages
        )
        if member.id != self.seller_id and not is_admin:
            await interaction.response.send_message(
                "Seul le vendeur ou un membre du staff peut marquer cette annonce comme vendue.",
                ephemeral=True,
            )
            return

        items = _load()
        item = next((entry for entry in items if entry.get("id") == self.product_id), None)
        if item is None:
            await interaction.response.send_message(
                "Cette annonce n'est plus enregistrée.", ephemeral=True
            )
            return
        if item.get("sold"):
            await interaction.response.send_message(
                "Cette annonce est déjà marquée comme vendue.", ephemeral=True
            )
            return

        item["sold"] = True
        _save(items)
        # Keep the original description, price, stats, seller and every image.
        # Only the main embed changes to the red Sold presentation; buttons disappear.
        await interaction.response.edit_message(
            embeds=_product_embeds(item, sold=True),
            view=None,
        )


def register_saved_product_views(bot: discord.Client) -> None:
    for item in _load():
        if not item.get("sold") and item.get("id") and item.get("seller_id"):
            bot.add_view(ProductView(str(item["id"]), int(item["seller_id"])))

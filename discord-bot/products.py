"""Account listings for the !accadd command."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

import discord

DATA_FILE = Path(__file__).with_name("products.json")


def load_products() -> list[dict]:
    try:
        data = json.loads(DATA_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except (OSError, json.JSONDecodeError):
        return []


def save_products(products: list[dict]) -> None:
    DATA_FILE.write_text(
        json.dumps(products, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def valid_url(url: str) -> bool:
    parsed = urlparse(url)
    return parsed.scheme in ("http", "https") and bool(parsed.netloc)


def build_embeds(product: dict, sold: bool = False) -> list[discord.Embed]:
    account_id = str(product.get("account_id") or product.get("id") or "Unknown")
    description = str(product.get("description") or "")
    name = str(product.get("name") or "").strip()

    if name:
        description = f"**{name}**\n\n{description}"

    if sold:
        description = f"Account **{account_id}** sold.\n\n{description}"

    color = discord.Color.red() if sold else discord.Color(0x242429)
    embed = discord.Embed(
        title="Sold" if sold else f"New Account {account_id}",
        description=description[:4096],
        color=color,
    )
    embed.add_field(
        name="💵 Price",
        value=str(product.get("price") or "N/A")[:1024],
        inline=False,
    )

    stats = str(product.get("stats") or "").strip()
    if stats:
        embed.add_field(name="Account stats", value=stats[:1024], inline=False)

    seller_id = product.get("seller_id")
    embed.add_field(
        name="PING",
        value=f"<@{seller_id}>" if seller_id else "Owner",
        inline=False,
    )

    footer = "FastToken"
    created_at = product.get("created_at")
    if created_at:
        try:
            date = datetime.fromisoformat(created_at)
            footer += " • " + date.strftime("%A, %B %d, %Y at %H:%M")
        except (TypeError, ValueError):
            pass
    embed.set_footer(text=footer)

    embeds = [embed]
    images = product.get("images") or (
        [product["image"]] if product.get("image") else []
    )
    for image_url in images[:9]:
        if isinstance(image_url, str) and valid_url(image_url):
            image_embed = discord.Embed(color=color)
            image_embed.set_image(url=image_url)
            embeds.append(image_embed)

    return embeds


class ProductModal(discord.ui.Modal, title="New Account"):
    name = discord.ui.TextInput(
        label="Account name",
        placeholder="Example: Smurf 31k",
        max_length=100,
    )
    description = discord.ui.TextInput(
        label="Description",
        style=discord.TextStyle.paragraph,
        placeholder="Describe the account...",
        max_length=1200,
    )
    price = discord.ui.TextInput(
        label="Price",
        placeholder="Example: 65€",
        max_length=50,
    )
    stats = discord.ui.TextInput(
        label="Statistics (optional)",
        style=discord.TextStyle.paragraph,
        required=False,
        max_length=900,
    )
    images = discord.ui.TextInput(
        label="Image URLs (one URL per line)",
        style=discord.TextStyle.paragraph,
        required=False,
        max_length=1500,
    )

    def __init__(self, seller_id: int):
        super().__init__(timeout=300)
        self.seller_id = seller_id

    async def on_submit(self, interaction: discord.Interaction) -> None:
        image_urls = [
            line.strip()
            for line in str(self.images.value).splitlines()
            if line.strip()
        ]

        if len(image_urls) > 9 or any(not valid_url(url) for url in image_urls):
            await interaction.response.send_message(
                "Invalid image URL. Use valid http(s) links, up to 9 images.",
                ephemeral=True,
            )
            return

        product_id = str(interaction.id)
        product = {
            "id": product_id,
            "account_id": product_id,
            "guild_id": interaction.guild_id,
            "channel_id": interaction.channel_id,
            "seller_id": self.seller_id,
            "name": str(self.name.value).strip(),
            "description": str(self.description.value).strip(),
            "price": str(self.price.value).strip(),
            "stats": str(self.stats.value).strip(),
            "images": image_urls,
            "sold": False,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }

        try:
            message = await interaction.channel.send(
                embeds=build_embeds(product),
                view=ProductView(product_id, self.seller_id),
                allowed_mentions=discord.AllowedMentions.none(),
            )
            product["message_id"] = message.id
            products = load_products()
            products.append(product)
            save_products(products)
        except (discord.HTTPException, OSError):
            await interaction.response.send_message(
                "Could not publish or save the listing. Check the bot permissions.",
                ephemeral=True,
            )
            return

        await interaction.response.send_message(
            "✅ Listing published!",
            ephemeral=True,
        )


class ProductCreateView(discord.ui.View):
    def __init__(self, owner_id: int):
        super().__init__(timeout=300)
        self.owner_id = owner_id

    @discord.ui.button(
        label="Create account",
        emoji="📝",
        style=discord.ButtonStyle.primary,
    )
    async def create(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button,
    ) -> None:
        if interaction.user.id != self.owner_id:
            await interaction.response.send_message(
                "Only the person who ran !accadd can use this panel.",
                ephemeral=True,
            )
            return

        await interaction.response.send_modal(ProductModal(self.owner_id))


class ProductView(discord.ui.View):
    def __init__(self, product_id: str, seller_id: int):
        super().__init__(timeout=None)
        self.product_id = str(product_id)
        self.seller_id = int(seller_id)
        self.buy.custom_id = f"product:buy:{self.product_id}"
        self.sold.custom_id = f"product:sold:{self.product_id}"

    @discord.ui.button(
        label="Buy Now",
        emoji="🛒",
        style=discord.ButtonStyle.success,
    )
    async def buy(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button,
    ) -> None:
        await interaction.response.send_message(
            f"Contact the seller: <@{self.seller_id}>",
            ephemeral=True,
            allowed_mentions=discord.AllowedMentions.none(),
        )

    @discord.ui.button(
        label="Sold",
        emoji="🏷️",
        style=discord.ButtonStyle.secondary,
    )
    async def sold(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button,
    ) -> None:
        is_staff = (
            isinstance(interaction.user, discord.Member)
            and (
                interaction.user.guild_permissions.administrator
                or interaction.user.guild_permissions.manage_messages
            )
        )
        if interaction.user.id != self.seller_id and not is_staff:
            await interaction.response.send_message(
                "Only the seller or staff can mark this listing as sold.",
                ephemeral=True,
            )
            return

        products = load_products()
        product = next(
            (entry for entry in products if str(entry.get("id")) == self.product_id),
            None,
        )
        if product is None:
            await interaction.response.send_message(
                "Listing not found in products.json.",
                ephemeral=True,
            )
            return

        if product.get("sold"):
            await interaction.response.send_message(
                "This listing is already marked as sold.",
                ephemeral=True,
            )
            return

        product["sold"] = True
        save_products(products)

        # Keep the original description, price, stats, seller and images.
        await interaction.response.edit_message(
            embeds=build_embeds(product, sold=True),
            view=None,
        )


def register_saved_product_views(bot: discord.Client) -> None:
    for product in load_products():
        if not product.get("sold") and product.get("id") and product.get("seller_id"):
            bot.add_view(
                ProductView(
                    str(product["id"]),
                    int(product["seller_id"]),
                )
            )

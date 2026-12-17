
"""Account listing panel for !accadd."""
import json
from pathlib import Path
from datetime import datetime, timezone
from urllib.parse import urlparse

import discord

DATA_FILE = Path(__file__).with_name("products.json")


def load_products():
    try:
        return json.loads(DATA_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []


def save_products(products):
    DATA_FILE.write_text(
        json.dumps(products, ensure_ascii=False, indent=2),
        encoding="utf-8"
    )


def valid_url(url):
    parsed = urlparse(url)
    return parsed.scheme in ("http", "https") and bool(parsed.netloc)


def make_embeds(product, sold=False):
    account_id = product["account_id"]

    description = product["description"]
    if sold:
        description = (
            f"Account **{account_id}** sold.\n\n"
            f"{description}"
        )

    embed = discord.Embed(
        title="Sold" if sold else f"New Account {account_id}",
        description=description,
        color=discord.Color.red() if sold else discord.Color.dark_grey()
    )

    embed.add_field(
        name="💵 Price",
        value=product["price"],
        inline=False
    )

    if product.get("stats"):
        embed.add_field(
            name="Account stats",
            value=product["stats"][:1024],
            inline=False
        )

    embed.add_field(
        name="PING",
        value=f"<@{product['seller_id']}>",
        inline=False
    )

    embed.set_footer(text="FastToken")

    embeds = [embed]

    for url in product.get("images", []):
        image_embed = discord.Embed(color=embed.color)
        image_embed.set_image(url=url)
        embeds.append(image_embed)

    return embeds


class ProductModal(discord.ui.Modal, title="New Account"):

    name = discord.ui.TextInput(
        label="Account name",
        max_length=100
    )

    description = discord.ui.TextInput(
        label="Description",
        style=discord.TextStyle.paragraph,
        max_length=1200
    )

    price = discord.ui.TextInput(
        label="Price",
        max_length=50
    )

    stats = discord.ui.TextInput(
        label="Statistics",
        style=discord.TextStyle.paragraph,
        required=False,
        max_length=900
    )

    images = discord.ui.TextInput(
        label="Image URLs (one per line)",
        style=discord.TextStyle.paragraph,
        required=False,
        max_length=1500
    )

    async def on_submit(self, interaction):
        image_urls = [
            url.strip()
            for url in str(self.images.value).splitlines()
            if url.strip()
        ]

        if any(not valid_url(url) for url in image_urls):
            await interaction.response.send_message(
                "Invalid image URL.",
                ephemeral=True
            )
            return

        account_id = str(interaction.id)

        product = {
            "id": account_id,
            "account_id": account_id,
            "name": str(self.name.value),
            "description": str(self.description.value),
            "price": str(self.price.value),
            "stats": str(self.stats.value),
            "images": image_urls,
            "seller_id": interaction.user.id,
            "sold": False,
            "created_at": datetime.now(timezone.utc).isoformat()
        }

        try:
            message = await interaction.channel.send(
                embeds=make_embeds(product),
                view=ProductView(account_id, interaction.user.id)
            )

            product["message_id"] = message.id
            products = load_products()
            products.append(product)
            save_products(products)

        except (discord.HTTPException, OSError):
            await interaction.response.send_message(
                "Could not publish the account.",
                ephemeral=True
            )
            return

        await interaction.response.send_message(
            "Account published!",
            ephemeral=True
        )


class ProductPanel(discord.ui.View):

    def __init__(self, owner_id):
        super().__init__(timeout=300)
        self.owner_id = owner_id

    @discord.ui.button(
        label="Create account",
        emoji="📝",
        style=discord.ButtonStyle.primary
    )
    async def create(self, interaction, button):
        if interaction.user.id != self.owner_id:
            await interaction.response.send_message(
                "This panel isn't yours.",
                ephemeral=True
            )
            return

        await interaction.response.send_modal(ProductModal())


class ProductView(discord.ui.View):

    def __init__(self, product_id, seller_id):
        super().__init__(timeout=None)
        self.product_id = product_id
        self.seller_id = seller_id

        self.buy.custom_id = f"product:buy:{product_id}"
        self.sold.custom_id = f"product:sold:{product_id}"

    @discord.ui.button(
        label="Buy Now",
        emoji="🛒",
        style=discord.ButtonStyle.success
    )
    async def buy(self, interaction, button):
        await interaction.response.send_message(
            f"Contact the seller: <@{self.seller_id}>",
            ephemeral=True
        )

    @discord.ui.button(
        label="Sold",
        emoji="🏷️",
        style=discord.ButtonStyle.secondary
    )
    async def sold(self, interaction, button):
        is_staff = (
            isinstance(interaction.user, discord.Member)
            and (
                interaction.user.guild_permissions.administrator
                or interaction.user.guild_permissions.manage_messages
            )
        )

        if interaction.user.id != self.seller_id and not is_staff:
            await interaction.response.send_message(
                "Only the seller or staff can mark this account as sold.",
                ephemeral=True
            )
            return

        products = load_products()

        product = next(
            (p for p in products if p["id"] == self.product_id),
            None
        )

        if product is None:
            await interaction.response.send_message(
                "Account not found.",
                ephemeral=True
            )
            return

        if product.get("sold"):
            await interaction.response.send_message(
                "Already sold.",
                ephemeral=True
            )
            return

        product["sold"] = True
        save_products(products)

        # Keep description, price, statistics, seller and images.
        await interaction.response.edit_message(
            embeds=make_embeds(product, sold=True),
            view=None
        )


def setup_products(bot):

    @bot.command(name="accadd")
    @commands.has_permissions(administrator=True)
    async def accadd(ctx):
        await ctx.send(
            "Create a new account listing:",
            view=ProductPanel(ctx.author.id)
        )

    for product in load_products():
        if not product.get("sold"):
            bot.add_view(
                ProductView(
                    product["id"],
                    int(product["seller_id"])
                )
            )

import logging
from datetime import datetime, time, timedelta
from typing import Dict, Tuple, Optional
import pytz
import asyncio
import aiohttp
from telegram import Update
from telegram.ext import (
    Application,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

# Bot configuration
BOT_TOKEN = "BOT-TOKEN"

# Bot state
BOT_ENABLED = True

# Allowed group IDs and their remaining limits
ALLOWED_GROUPS = {
    -1234567890: {"name": "Main Group", "remain": 100, "initial_remain": 100},
    -1234567890: {"name": "Friend Group", "remain": 50, "initial_remain": 50},
}

# Admin user IDs
ADMIN_USER_IDS = {123456789}

# API Configuration
API_URL = "https://your-like-api.vercel.app/like"
API_TIMEOUT = 120  # 2 minutes timeout
API_RETRIES = 3  # Number of retry attempts

# Initialize logging
logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO
)
logger = logging.getLogger(__name__)

class BotData:
    user_daily_usage: Dict[int, Dict[int, bool]] = {}

bot_data = BotData()

async def reset_daily_limits(context: ContextTypes.DEFAULT_TYPE) -> None:
    """Reset daily usage limits at 4 AM IST."""
    bot_data.user_daily_usage = {}
    for group_id in ALLOWED_GROUPS:
        ALLOWED_GROUPS[group_id]["remain"] = ALLOWED_GROUPS[group_id]["initial_remain"]
    logger.info("Daily limits reset at 4 AM IST")

async def is_user_allowed(update: Update, context: ContextTypes.DEFAULT_TYPE) -> Tuple[bool, str]:
    """Check if user is allowed to use the command."""
    global BOT_ENABLED
    
    if not BOT_ENABLED:
        return False, "🔴 Bot is currently disabled by admin."
        
    user_id = update.effective_user.id
    chat_id = update.effective_chat.id
    
    if chat_id not in ALLOWED_GROUPS:
        return False, "❌ This bot only works in specific groups."
    
    if user_id in ADMIN_USER_IDS:
        return True, ""
    
    if bot_data.user_daily_usage.get(chat_id, {}).get(user_id, False):
        return False, "⏳ You can only use this once per day. Try again after 4 AM IST."
    
    if ALLOWED_GROUPS[chat_id]["remain"] <= 0:
        return False, "🔴 No remaining uses left. Resets at 4 AM IST."
    
    return True, ""

async def call_like_api(region: str, uid: str) -> Optional[dict]:
    """Make API request with enhanced error handling."""
    params = {"uid": uid, "server_name": region}
    
    for attempt in range(API_RETRIES):
        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(
                    API_URL,
                    params=params,
                    timeout=aiohttp.ClientTimeout(total=API_TIMEOUT)
                ) as response:
                    
                    if response.status != 200:
                        logger.warning(f"API returned status {response.status}")
                        continue
                        
                    data = await response.json()
                    if data.get("status") == 1:
                        return data
                    
                    logger.warning(f"API error: {data.get('message', 'No error message')}")
                    return None
                    
        except asyncio.TimeoutError:
            logger.warning(f"Timeout on attempt {attempt + 1}")
            if attempt < API_RETRIES - 1:
                await asyncio.sleep(5)
            continue
                
        except Exception as e:
            logger.error(f"API call failed: {str(e)}")
            if attempt < API_RETRIES - 1:
                await asyncio.sleep(2)
            continue
    
    return None

async def like_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle /like and /likes commands."""
    try:
        chat_id = update.effective_chat.id
        user_id = update.effective_user.id
        
        # Check if bot is enabled
        if not BOT_ENABLED:
            await update.message.reply_text("🔴 Bot is currently disabled by admin.")
            return
            
        # Validate command context
        if update.effective_chat.type == "private":
            await update.message.reply_text("🔒 This bot only works in group chats.")
            return
            
        if chat_id not in ALLOWED_GROUPS:
            await update.message.reply_text("🚫 This bot only works in authorized groups.")
            return
            
        if len(context.args) < 2:
            await update.message.reply_text("📝 Usage: /like {region} {uid}\nExample: /like ind 2437607413")
            return
            
        region, uid = context.args[0], context.args[1]
        
        # Check permissions
        allowed, reason = await is_user_allowed(update, context)
        if not allowed:
            await update.message.reply_text(reason)
            return
            
        # Send processing message
        processing_msg = await update.message.reply_text(
            f"⏳ Sending likes to UID {uid}...\n"
            f"Please wait (may take 1-2 minutes)"
        )
        
        # Show typing indicator
        await context.bot.send_chat_action(
            chat_id=chat_id,
            action="typing"
        )
        
        # Call API
        api_data = await call_like_api(region, uid)
        
        if not api_data:
            await processing_msg.edit_text(
                "⚠️ Failed to process request:\n"
                "• Server may be busy\n"
                "• Invalid UID/region\n"
                "• Try again later"
            )
            return
            
        # Update usage
        if user_id not in ADMIN_USER_IDS:
            if chat_id not in bot_data.user_daily_usage:
                bot_data.user_daily_usage[chat_id] = {}
            bot_data.user_daily_usage[chat_id][user_id] = True
            ALLOWED_GROUPS[chat_id]["remain"] -= 1
        
        # Format response
        response_msg = (
            f"✅ Successfully sent likes!\n\n"
            f"👤 Player: {api_data['PlayerNickname']}\n"
            f"🆔 UID: {api_data['UID']}\n"
            f"❤️ Likes before: {api_data['LikesbeforeCommand']}\n"
            f"❤️ Likes after: {api_data['LikesafterCommand']}\n"
            f"✨ Added: {api_data['LikesGivenByAPI']}\n\n"
            "Join our community: [NR CODEX](https://t.me/nr_codex)"
        )
        
        await processing_msg.edit_text(response_msg, parse_mode="Markdown")
        
    except Exception as e:
        logger.error(f"Command error: {str(e)}", exc_info=True)
        if 'processing_msg' in locals():
            await processing_msg.edit_text("⚠️ An unexpected error occurred. Please try again.")
        else:
            await update.message.reply_text("⚠️ An error occurred. Please try again.")

async def remain_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Show remaining request limits."""
    try:
        chat_id = update.effective_chat.id
        user_id = update.effective_user.id
        
        if not BOT_ENABLED:
            await update.message.reply_text("🔴 Bot is currently disabled by admin.")
            return
            
        if chat_id not in ALLOWED_GROUPS:
            await update.message.reply_text("❌ This bot only works in specific groups.")
            return
            
        group = ALLOWED_GROUPS[chat_id]
        now = datetime.now(pytz.timezone('Asia/Kolkata'))
        
        # Calculate reset time (4 AM IST)
        reset_time = (now + timedelta(days=1)).replace(
            hour=4, minute=0, second=0, microsecond=0
        ) if now.hour >= 4 else now.replace(
            hour=4, minute=0, second=0, microsecond=0
        )
        
        # Format response
        response = (
            f"📊 Limits for {group['name']}:\n\n"
            f"🔄 Remaining: {group['remain']}/{group['initial_remain']}\n"
            f"⏰ Resets at: {reset_time.strftime('%Y-%m-%d %H:%M:%S %Z')}\n"
            f"👤 Your limit: {'∞ (Admin)' if user_id in ADMIN_USER_IDS else '1/1'}\n\n"
            f"Note: Daily reset at 4 AM IST"
        )
        
        await update.message.reply_text(response)
        
    except Exception as e:
        logger.error(f"Remain command error: {str(e)}")
        await update.message.reply_text("⚠️ Couldn't check limits. Please try again.")

async def off_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Turn off the bot (admin only)."""
    global BOT_ENABLED
    
    user_id = update.effective_user.id
    if user_id not in ADMIN_USER_IDS:
        await update.message.reply_text("🚫 Only admins can use this command.")
        return
    
    BOT_ENABLED = False
    logger.info(f"Bot disabled by admin {user_id}")
    await update.message.reply_text("🔴 Bot has been disabled for all groups.")

async def on_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Turn on the bot (admin only)."""
    global BOT_ENABLED
    
    user_id = update.effective_user.id
    if user_id not in ADMIN_USER_IDS:
        await update.message.reply_text("🚫 Only admins can use this command.")
        return
    
    BOT_ENABLED = True
    logger.info(f"Bot enabled by admin {user_id}")
    await update.message.reply_text("🟢 Bot has been enabled for all groups.")

async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle errors in the telegram bot."""
    logger.error("Exception while handling an update:", exc_info=context.error)
    
    if isinstance(update, Update) and update.message:
        await update.message.reply_text("⚠️ A system error occurred. Please try again later.")

def main() -> None:
    """Start the bot with enhanced configuration."""
    app = Application.builder().token(BOT_TOKEN).build()
    
    # Add handlers
    app.add_handler(CommandHandler(["like", "likes"], like_command))
    app.add_handler(CommandHandler("remain", remain_command))
    app.add_handler(CommandHandler("off", off_command))
    app.add_handler(CommandHandler("on", on_command))
    
    # Error handler
    app.add_error_handler(error_handler)
    
    # Schedule daily reset
    job_queue = app.job_queue
    if job_queue:
        # 4 AM IST = 22:30 UTC (for standard time)
        reset_time = time(hour=22, minute=30, tzinfo=pytz.UTC)
        job_queue.run_daily(reset_daily_limits, time=reset_time)
    
    # Start bot
    logger.info("Bot is starting...")
    app.run_polling(drop_pending_updates=True)

if __name__ == "__main__":
    main()
import os
import io
import PIL.Image
import asyncio
import nest_asyncio
import textwrap
from pyrogram import Client, filters, idle
from pyrogram.types import (
    Message,
    InlineKeyboardMarkup,
    InlineKeyboardButton,
    Poll,
    CallbackQuery
)
from pyrogram.enums import PollType
import google.generativeai as genai
import google.api_core.exceptions

# ========= Configuration Storage =========
class Config:
    def __init__(self):
        # আপনার User ID এবং Channel ID এখানে দিন
        self.AUTHORIZED_USERS = {7145991193}
        self.TARGET_CHANNEL = -1002464876558
        self.PREFIX = "[POLL]"
        
        # API Keys
        self.GOOGLE_API_KEYS = [
            "AIzaSyAWIF6faUC8NAwAUxEzASaOm4SeCK4s3co",
            "AIzaSyC31vsa__Dee0W2rqMRMW0AIe-jRuXgOgk"
        ]
        self.api_key_index = 0
        
        self.EXPLANATION_LINK = "t.me/link" 
        self.EXPLANATION_ENABLED = True
        self.PREFIX_ENABLED = True

    def get_next_api_key(self):
        """Rotates API keys to avoid hitting limits quickly."""
        key = self.GOOGLE_API_KEYS[self.api_key_index]
        self.api_key_index = (self.api_key_index + 1) % len(self.GOOGLE_API_KEYS)
        return key

config = Config()

# ========= Bot Setup =========
API_ID = 26400657
API_HASH = "c20ddfa6c36b3fb15cabc735c180f738"
BOT_TOKEN = "8470502437:AAGO4dNVnpiHtjq7wkKVpP81HU5iHelhXyQ"
MODEL_NAME = "gemini-2.0-flash" 

app = Client("mcq_quiz_bot", api_id=API_ID, api_hash=API_HASH, bot_token=BOT_TOKEN)

# Memory Storage
created_polls = {}
pending_edits = {} # {user_id: poll_message_id}

async def is_authorized(user_id):
    return user_id in config.AUTHORIZED_USERS

# ========= Admin Command Handler =========
@app.on_message(filters.command(["01869293233"]))
async def manage_authorized_users(client: Client, message: Message):
    if message.from_user.id not in config.AUTHORIZED_USERS:
        return await message.reply_text("🚫 Unauthorized access.")

    if len(message.command) < 2:
        user_list = ", ".join(f"`{uid}`" for uid in config.AUTHORIZED_USERS)
        return await message.reply_text(
            f"🔐 **Authorized Users:**\n{user_list}\n\n"
            "**Usage:**\n"
            "`/01869293233 add <user_id>`\n"
            "`/01869293233 remove <user_id>`"
        )

    action = message.command[1].lower()
    if len(message.command) < 3:
        return await message.reply_text("❌ User ID required.")

    try:
        user_id_to_manage = int(message.command[2])
    except ValueError:
        return await message.reply_text("❌ User ID must be a number.")

    if action == "add":
        config.AUTHORIZED_USERS.add(user_id_to_manage)
        await message.reply_text(f"✅ User `{user_id_to_manage}` added.")
    elif action == "remove":
        if user_id_to_manage in config.AUTHORIZED_USERS and len(config.AUTHORIZED_USERS) == 1:
            return await message.reply_text("❌ Cannot remove the last admin.")
        config.AUTHORIZED_USERS.discard(user_id_to_manage)
        await message.reply_text(f"✅ User `{user_id_to_manage}` removed.")
    else:
        await message.reply_text("❌ Invalid action. Use 'add' or 'remove'.")

# ========= Settings Handlers =========
async def get_settings_markup_and_text():
    exp_status = "ON" if config.EXPLANATION_ENABLED else "OFF"
    prefix_status = "ON" if config.PREFIX_ENABLED else "OFF"
    
    exp_button_text = f"Explanation {'OFF' if config.EXPLANATION_ENABLED else 'ON'}"
    prefix_button_text = f"Prefix {'OFF' if config.PREFIX_ENABLED else 'ON'}"

    text = (
        f"⚙️ **Current Settings:**\n\n"
        f"• Channel ID: `{config.TARGET_CHANNEL}`\n"
        f"• Prefix: `{config.PREFIX}` (Status: **{prefix_status}**)\n"
        f"• Expl. Link: `{config.EXPLANATION_LINK}` (Status: **{exp_status}**)"
    )
    markup = InlineKeyboardMarkup([
        [InlineKeyboardButton(exp_button_text, callback_data="toggle_explanation")],
        [InlineKeyboardButton(prefix_button_text, callback_data="toggle_prefix")],
        [InlineKeyboardButton("📢 Change Channel ID", callback_data="set_channel")],
        [InlineKeyboardButton("🏷️ Change Prefix", callback_data="set_prefix")],
        [InlineKeyboardButton("🔗 Change Link", callback_data="set_link")],
        [InlineKeyboardButton("❌ Close", callback_data="close_settings")]
    ])
    return text, markup

@app.on_message(filters.command(["settings"]))
async def settings_cmd(client: Client, message: Message):
    if not await is_authorized(message.from_user.id): return await message.reply_text("🚫 Unauthorized Access")
    settings_text, settings_markup = await get_settings_markup_and_text()
    await message.reply_text(settings_text, reply_markup=settings_markup)

@app.on_callback_query(filters.regex(r"^(toggle_explanation|toggle_prefix|set_channel|set_prefix|set_link|close_settings)$"))
async def handle_settings_callbacks(client: Client, callback: CallbackQuery):
    if not await is_authorized(callback.from_user.id): return await callback.answer("🚫 Unauthorized", show_alert=True)

    action = callback.data
    
    if action == "toggle_explanation":
        config.EXPLANATION_ENABLED = not config.EXPLANATION_ENABLED
        await callback.answer(f"Explanation is now {'ON' if config.EXPLANATION_ENABLED else 'OFF'}")
    
    elif action == "toggle_prefix":
        config.PREFIX_ENABLED = not config.PREFIX_ENABLED
        await callback.answer(f"Prefix is now {'ON' if config.PREFIX_ENABLED else 'OFF'}")

    elif action in ["set_channel", "set_prefix", "set_link"]:
        prompts = {
            "set_channel": "📢 Send new Channel ID:",
            "set_prefix": "🏷️ Send new Prefix:",
            "set_link": "🔗 Send new Explanation Link:",
        }
        await callback.message.edit_text(prompts[action])
        return await callback.answer()

    elif action == "close_settings":
        await callback.message.delete()
        return await callback.answer("Settings closed")
    
    settings_text, settings_markup = await get_settings_markup_and_text()
    await callback.message.edit_text(settings_text, reply_markup=settings_markup)


# ========= Input Handler (Settings & Question Edit) =========
@app.on_message(filters.private & ~filters.command(["start", "help", "mcq", "send", "settings", "01869293233"]))
async def handle_text_input(client: Client, message: Message):
    if not await is_authorized(message.from_user.id): return

    # 1. Edit Question Handling
    if message.from_user.id in pending_edits:
        poll_id = pending_edits[message.from_user.id]
        if poll_id in created_polls:
            new_question = message.text.strip()
            
            if config.PREFIX_ENABLED and not new_question.startswith(config.PREFIX):
                new_question = f"{config.PREFIX}\n\n{new_question}"
            elif not config.PREFIX_ENABLED and new_question.startswith(config.PREFIX):
                 new_question = new_question.replace(f"{config.PREFIX}\n\n", "")

            poll_data = created_polls[poll_id]
            poll_data["question"] = new_question
            
            await recreate_poll_preview(client, message.chat.id, poll_id, poll_data)
            await message.reply(f"✅ Question updated!")
        
        del pending_edits[message.from_user.id]
        return

    # 2. Settings Input Handling
    if not message.reply_to_message or not message.reply_to_message.from_user.is_self: return

    reply_text = message.reply_to_message.text
    original_message = message.reply_to_message

    if "Channel ID" in reply_text:
        try:
            config.TARGET_CHANNEL = int(message.text.strip())
            await message.reply(f"✅ Channel ID updated: `{config.TARGET_CHANNEL}`")
        except ValueError:
            await message.reply("❌ Invalid Channel ID!")
    elif "Prefix" in reply_text:
        config.PREFIX = message.text.strip()
        await message.reply(f"✅ Prefix updated: `{config.PREFIX}`")
    elif "Explanation Link" in reply_text:
        config.EXPLANATION_LINK = message.text.strip()
        await message.reply(f"✅ Link updated: `{config.EXPLANATION_LINK}`")
    
    await original_message.delete()


# ========= MCQ Generation Logic =========
@app.on_message(filters.command(["mcq"]))
async def mcq_cmd(client: Client, message: Message):
    global created_polls
    if not await is_authorized(message.from_user.id): return await message.reply_text("🚫 Unauthorized Access")
    if not message.reply_to_message or not message.reply_to_message.photo: return await message.reply_text("❌ Reply to an image to generate MCQs.")

    # Determine Mode
    mode = "normal"
    if len(message.command) > 1 and message.command[1].lower() == 'b':
        mode = "big"

    status_text = "🔍 **Scanning for Big Conceptual Questions...**" if mode == "big" else "🔍 **Scanning for High-Density Questions...**"
    status_msg = await message.reply(status_text)
    
    api_key = "" 

    try:
        api_key = config.get_next_api_key()
        genai.configure(api_key=api_key)
        model = genai.GenerativeModel(MODEL_NAME)

        img_data = await client.download_media(message.reply_to_message, in_memory=True)
        img = PIL.Image.open(io.BytesIO(img_data.getbuffer()))

        # === PROMPT ENGINEERING ===
        
        # 1. Normal Mode (High Quantity)
        prompt_normal = textwrap.dedent("""
            # Role: Strict Educational Data Extractor
            # Goal: Extract EVERY SINGLE fact and highlighted line into a Bengali MCQ.
            # Instructions:
            - Create a separate MCQ for **EVERY** highlighted/underlined sentence.
            - Do NOT summarize. I want maximum quantity (15-30 questions).
            - Output format must be strictly followed.
        """)

        # 2. Big Mode (UPDATED: High Quantity + Deep Concepts)
        prompt_big = textwrap.dedent("""
            # Role: Expert Advanced Question Setter
            # Goal: Create deep, conceptual MCQs with informative options for EVERY important concept.
            # Instructions:
            - Focus on "Concepts", "Processes", "Causes", and "Differences".
            - **Quantity:** I need MAXIMUM quantity. Cover the entire page. Generate **15-30 questions** just like a standard high-density test.
            - **Options:** Options should be full sentences/statements but **MUST BE UNDER 100 CHARACTERS**.
            - If a sentence is too long, shorten it intelligently to fit Telegram's limit.
            - Do NOT summarize. If there are 20 concepts, make 20 big questions.
            - Language: Bengali.
        """)

        base_prompt = prompt_big if mode == "big" else prompt_normal

        full_prompt = base_prompt + textwrap.dedent("""
            
            # Output Format Pattern (Strictly follow this):
            প্রশ্ন: [Question text in Bengali]
            ক) [Option A]
            খ) [Option B]
            গ) [Option C]
            ঘ) [Option D]
            সঠিক উত্তর: [Just the option letter like ক, খ, গ, or ঘ]
            ব্যাখ্যা: [Short explanation from the book in Bengali]

            -- Next Question --
        """)
        
        response = await asyncio.to_thread(
            model.generate_content, 
            [full_prompt, img],
            generation_config=genai.types.GenerationConfig(
                temperature=0.3, 
                max_output_tokens=8192
            )
        )

        extracted_text = response.text

        # Text Parsing Logic
        question_blocks = []
        current_block = {}
        OPTION_LABELS = ["ক", "খ", "গ", "ঘ"]

        lines = extracted_text.split('\n')
        for line in lines:
            line = line.strip()
            if not line: continue
            
            clean_line = line.replace('*', '').strip()

            if clean_line.startswith("প্রশ্ন:") or clean_line.startswith("প্রশ্ন :"):
                if current_block: question_blocks.append(current_block)
                current_block = {"question": clean_line.split(":", 1)[1].strip(), "options": {}, "correct": "", "explanation": ""}
            
            elif clean_line.startswith(tuple(f"{label})" for label in OPTION_LABELS)):
                parts = clean_line.split(")", 1)
                if len(parts) == 2:
                    current_block["options"][parts[0].strip()] = parts[1].strip()
            
            elif clean_line.startswith("সঠিক উত্তর:"):
                ans = clean_line.split(":", 1)[1].strip()
                for label in OPTION_LABELS:
                    if label in ans:
                        current_block["correct"] = label
                        break
            
            elif clean_line.startswith("ব্যাখ্যা:"):
                current_block["explanation"] = clean_line.split(":", 1)[1].strip()

        if current_block: question_blocks.append(current_block)
        
        created_polls.clear()
        
        if not question_blocks:
            return await status_msg.edit_text("❌ No questions extracted. Please ensure the image is clear.")

        count = 0
        for i, block in enumerate(question_blocks):
            try:
                found_labels = sorted(block.get("options", {}).keys())
                if not found_labels or not block.get("correct"): 
                    continue

                # === CRITICAL FIX: TRUNCATE OPTIONS TO 100 CHARS ===
                options_list = []
                for label in found_labels:
                    opt_text = block['options'][label]
                    if len(opt_text) > 100:
                        opt_text = opt_text[:97] + "..." # Truncate and add ellipsis
                    options_list.append(opt_text)
                
                try:
                    correct_option_id = found_labels.index(block['correct'])
                except ValueError:
                    correct_option_id = 0 

                question_text = block['question']
                if config.PREFIX_ENABLED:
                    question_text = f"{config.PREFIX}\n\n{question_text}"
                
                poll_explanation = None
                if config.EXPLANATION_ENABLED:
                    if block.get("explanation"):
                        poll_explanation = block["explanation"][:195] 
                    elif config.EXPLANATION_LINK:
                        poll_explanation = f"Details: {config.EXPLANATION_LINK}"

                poll_message = await client.send_poll(
                    chat_id=message.chat.id,
                    question=question_text,
                    options=options_list,
                    correct_option_id=correct_option_id,
                    type=PollType.QUIZ,
                    explanation=poll_explanation,
                    is_anonymous=True
                )

                poll_data = { 
                    "question": question_text, 
                    "options": options_list, 
                    "correct_option_id": correct_option_id, 
                    "option_labels": found_labels, 
                    "explanation": poll_explanation 
                }
                created_polls[poll_message.id] = poll_data

                markup = InlineKeyboardMarkup([
                    [InlineKeyboardButton("✏️ Edit Question", callback_data=f"editq_{poll_message.id}"), 
                     InlineKeyboardButton("✏️ Edit Answer", callback_data=f"edita_{poll_message.id}")],
                    [InlineKeyboardButton("🗑️ Delete", callback_data=f"delete_{poll_message.id}")]
                ])
                await poll_message.edit_reply_markup(reply_markup=markup)
                
                count += 1
                await asyncio.sleep(1.5) 
                
            except Exception as e:
                # Log error but don't crash
                print(f"Skipped poll due to error: {e}")
                continue

        final_msg = f"✅ Generated **{count}** {'Big/Conceptual' if mode == 'big' else 'High-Density'} MCQs!\n\n⏳ **Resting for 15s...**"
        await status_msg.edit_text(final_msg)
        
        await asyncio.sleep(15)
        await status_msg.edit_text(final_msg.replace("⏳ **Resting for 15s...**", "📢 Use `/send` to publish."))

    except google.api_core.exceptions.ResourceExhausted as e:
        await status_msg.edit_text(f"❌ API Limit reached for key (...{api_key[-4:]}).")
    except Exception as e:
        await status_msg.edit_text(f"❌ Error: {e}")


# ========= Poll Action Handlers (Edit/Delete) =========
@app.on_callback_query(filters.regex(r"^(delete|editq|edita)_(\d+)"))
async def handle_poll_actions(client: Client, callback: CallbackQuery):
    if not await is_authorized(callback.from_user.id):
        return await callback.answer("🚫 Unauthorized", show_alert=True)

    action = callback.matches[0].group(1)
    message_id = int(callback.matches[0].group(2))

    if message_id not in created_polls:
        return await callback.answer("❌ Poll expired or deleted.", show_alert=True)

    if action == "delete":
        del created_polls[message_id]
        await callback.message.delete()
        await callback.answer("🗑️ Poll deleted.", show_alert=False)

    elif action == "editq": # Edit Question
        pending_edits[callback.from_user.id] = message_id
        await callback.message.reply_text(
            "✏️ **Send the new Question text:**",
            quote=True
        )
        await callback.answer()

    elif action == "edita": # Edit Answer
        poll_data = created_polls[message_id]
        buttons = []
        for i, label in enumerate(poll_data["option_labels"]):
            buttons.append(
                InlineKeyboardButton(
                    f"{label} {poll_data['options'][i]}",
                    callback_data=f"setcorrect_{message_id}_{i}"
                )
            )

        markup = InlineKeyboardMarkup([[btn] for btn in buttons])
        await callback.message.edit_text(
            "✏️ Select new Correct Answer:",
            reply_markup=markup
        )
        await callback.answer()

# Helper Function to Recreate Poll
async def recreate_poll_preview(client, chat_id, old_msg_id, poll_data):
    global created_polls
    
    try:
        new_poll_message = await client.send_poll(
            chat_id=chat_id,
            question=poll_data["question"],
            options=poll_data["options"],
            correct_option_id=poll_data["correct_option_id"],
            type=PollType.QUIZ,
            explanation=poll_data.get("explanation"),
            is_anonymous=True
        )
        
        del created_polls[old_msg_id]
        created_polls[new_poll_message.id] = poll_data
        
        markup = InlineKeyboardMarkup([
            [InlineKeyboardButton("✏️ Edit Question", callback_data=f"editq_{new_poll_message.id}"), 
             InlineKeyboardButton("✏️ Edit Answer", callback_data=f"edita_{new_poll_message.id}")],
            [InlineKeyboardButton("🗑️ Delete", callback_data=f"delete_{new_poll_message.id}")]
        ])
        await new_poll_message.edit_reply_markup(reply_markup=markup)
        return new_poll_message

    except Exception as e:
        print(f"Error recreating poll: {e}")
        return None

@app.on_callback_query(filters.regex(r"^setcorrect_(\d+)_(\d+)"))
async def set_correct_answer(client: Client, callback: CallbackQuery):
    if not await is_authorized(callback.from_user.id): return

    old_msg_id = int(callback.matches[0].group(1))
    new_correct_index = int(callback.matches[0].group(2))

    if old_msg_id not in created_polls:
        await callback.message.delete()
        return await callback.answer("❌ Poll not found.", show_alert=True)

    poll_data = created_polls[old_msg_id]
    poll_data["correct_option_id"] = new_correct_index

    await callback.message.delete() 
    await recreate_poll_preview(client, callback.message.chat.id, old_msg_id, poll_data)
    await callback.answer("✅ Correct answer updated!")

# ========= Send to Channel =========
@app.on_message(filters.command(["send"]))
async def send_to_channel(client: Client, message: Message):
    global created_polls
    if not await is_authorized(message.from_user.id): return await message.reply_text("🚫 Unauthorized")
    if not created_polls: return await message.reply_text("❌ No polls to send.")

    status_msg = await message.reply(f"📢 Sending polls to channel `{config.TARGET_CHANNEL}`...")
    success_count = 0
    polls_to_send = list(created_polls.values())

    for poll in polls_to_send:
        try:
            await client.send_poll(
                chat_id=config.TARGET_CHANNEL,
                question=poll["question"],
                options=poll["options"],
                correct_option_id=poll["correct_option_id"],
                type=PollType.QUIZ,
                explanation=poll.get("explanation"),
                is_anonymous=True
            )
            success_count += 1
            await asyncio.sleep(4) 
        except Exception as e:
            await message.reply(f"Error sending '{poll['question'][:20]}...': {e}")
            continue

    await status_msg.edit_text(f"✅ Sent {success_count}/{len(polls_to_send)} polls successfully.")
    created_polls.clear()

@app.on_message(filters.command(["start", "help"]))
async def start_help_command(client: Client, message: Message):
    if not await is_authorized(message.from_user.id): return await message.reply_text("🚫 Access Denied.")
    help_text = textwrap.dedent("""
        **📚 Smart MCQ Generator Bot**
        
        1. **/mcq** - Reply to image for **Normal** (High Density) MCQs.
        2. **/mcq b** - Reply to image for **Big** (Conceptual, Max Quantity) MCQs.
        3. **/send** - Publish generated polls.
        4. **/settings** - Configure bot.
        
    """)
    await message.reply_text(help_text)

# ========= Start Bot =========
async def main():
    print("🤖 Bot is starting...")
    await app.start()
    print("✅ Bot is now online!")
    await idle()
    await app.stop()

if __name__ == "__main__":
    nest_asyncio.apply()
    asyncio.run(main())

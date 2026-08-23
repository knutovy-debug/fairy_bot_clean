import os
import sqlite3
import shutil
from datetime import datetime
from telegram import Update, ReplyKeyboardMarkup
from telegram.ext import (
    Application, CommandHandler, MessageHandler,
    filters, ConversationHandler, ContextTypes
)
import config
from elevenlabs import ElevenLabs
import openai

# ---- Проверка pydub и ffmpeg ----
try:
    from pydub import AudioSegment
    PYDUB_AVAILABLE = True
except ImportError:
    PYDUB_AVAILABLE = False

FFMPEG_AVAILABLE = shutil.which("ffmpeg") is not None

# ---- Инициализация ----
openai.api_key = config.OPENAI_API_KEY
eleven_client = ElevenLabs(api_key=config.ELEVENLABS_API_KEY)

# ---- Голоса (проверенные) ----
VOICES = {
    "Мужской (Adam)": "pNInz6obpgDQGcFmaJgB",
    "Женский (Sarah)": "EXAVITQu4vr4xnSDxMaL",
}

# ---- База данных ----
def init_db():
    conn = sqlite3.connect('stories.db')
    c = conn.cursor()
    c.execute('''
        CREATE TABLE IF NOT EXISTS stories (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            name TEXT,
            topic TEXT,
            length TEXT,
            moral TEXT,
            story_text TEXT,
            audio_path TEXT,
            created_at TEXT
        )
    ''')
    conn.commit()
    conn.close()

init_db()

def save_story(user_id, name, topic, length, moral, story_text, audio_path):
    conn = sqlite3.connect('stories.db')
    c = conn.cursor()
    c.execute('''
        INSERT INTO stories (user_id, name, topic, length, moral, story_text, audio_path, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
    ''', (user_id, name, topic, length, moral, story_text, audio_path, datetime.now().isoformat()))
    conn.commit()
    conn.close()

def get_user_stories(user_id):
    conn = sqlite3.connect('stories.db')
    c = conn.cursor()
    c.execute('SELECT id, name, topic, created_at FROM stories WHERE user_id = ? ORDER BY created_at DESC', (user_id,))
    rows = c.fetchall()
    conn.close()
    return rows

# ---- Состояния диалога ----
NAME, TOPIC, LENGTH, MORAL, VOICE = range(5)

# ---- Примеры тем (для кнопок) ----
TOPIC_EXAMPLES = [
    "Космос", "Динозавры", "Принцессы", "Волшебство",
    "Пираты", "Лесные приключения", "Супергерои",
    "Подводный мир", "Путешествия во времени", "Роботы"
]

# ---- Команды ----
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "✨ Привет! Я бот для персонализированных аудиосказок.\n"
        "📖 /story – создать сказку (имя → тема → длина → мораль → голос).\n"
        "🎤 /set_voice – выбрать голос по умолчанию.\n"
        "📚 /my_stories – мои сохранённые сказки.\n"
        "🎧 /voice <текст> – тестовая озвучка."
    )

async def voice(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = " ".join(context.args)
    if not text:
        await update.message.reply_text("Пример: /voice Привет, мир!")
        return
    try:
        await update.message.reply_text("🎧 Озвучиваю...")
        voice_id = context.user_data.get('selected_voice_id', "pNInz6obpgDQGcFmaJgB")
        audio_gen = eleven_client.text_to_speech.convert(
            voice_id=voice_id,
            text=text,
            model_id="eleven_multilingual_v2",
            output_format="mp3_44100_128",
        )
        audio_bytes = b"".join(audio_gen)
        await update.message.reply_audio(audio_bytes, caption="✅ Готово!")
    except Exception as e:
        await update.message.reply_text(f"❌ Ошибка: {e}")

async def set_voice(update: Update, context: ContextTypes.DEFAULT_TYPE):
    keyboard = [[name] for name in VOICES.keys()]
    reply_markup = ReplyKeyboardMarkup(keyboard, one_time_keyboard=True, resize_keyboard=True)
    await update.message.reply_text("🎤 Выберите голос по умолчанию:", reply_markup=reply_markup)

async def handle_global_voice_choice(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chosen = update.message.text
    if chosen in VOICES:
        context.user_data['selected_voice_id'] = VOICES[chosen]
        await update.message.reply_text(f"✅ Голос '{chosen}' сохранён.")
    else:
        await update.message.reply_text("❌ Выберите из предложенных.")

async def my_stories(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    stories = get_user_stories(user_id)
    if not stories:
        await update.message.reply_text("У вас пока нет сохранённых сказок.")
        return
    msg = "📚 Ваши сказки:\n\n"
    for story in stories[:10]:
        msg += f"• {story[1]} – {story[2]} ({story[3][:10]})\n"
    await update.message.reply_text(msg)

# ---- Диалог создания сказки ----
async def story_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("📖 Напиши имя ребёнка (главного героя):")
    return NAME

async def story_name(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data['story_name'] = update.message.text.strip()
    # Показываем кнопки с примерами тем
    keyboard = [[topic] for topic in TOPIC_EXAMPLES]
    reply_markup = ReplyKeyboardMarkup(keyboard, one_time_keyboard=True, resize_keyboard=True)
    await update.message.reply_text(
        "✏️ Теперь напиши тему сказки (или выбери из примеров ниже):",
        reply_markup=reply_markup
    )
    return TOPIC

async def story_topic(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data['story_topic'] = update.message.text.strip()
    await update.message.reply_text("📏 Выбери длину: короткая, средняя или длинная.")
    return LENGTH

async def story_length(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data['story_length'] = update.message.text.strip()
    await update.message.reply_text("💡 Какая мораль? (дружба, смелость, честность, или своя)")
    return MORAL

async def story_moral(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data['story_moral'] = update.message.text.strip()
    keyboard = [[name] for name in VOICES.keys()]
    reply_markup = ReplyKeyboardMarkup(keyboard, one_time_keyboard=True, resize_keyboard=True)
    await update.message.reply_text("🎤 Теперь выбери голос для озвучки:", reply_markup=reply_markup)
    return VOICE

async def story_voice(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chosen = update.message.text
    if chosen not in VOICES:
        await update.message.reply_text("❌ Пожалуйста, выбери голос из списка.")
        return VOICE

    voice_id = VOICES[chosen]
    context.user_data['selected_voice_id'] = voice_id

    name = context.user_data['story_name']
    topic = context.user_data['story_topic']
    length = context.user_data['story_length']
    moral = context.user_data['story_moral']

    await update.message.reply_text(f"✅ Выбран голос '{chosen}'. Генерирую сказку...")

    try:
        # ---- Генерация текста ----
        prompt = (
            f"Напиши {length} сказку для ребёнка 5-7 лет. "
            f"Главный герой – {name}. Тема: {topic}. "
            f"Мораль: {moral}. Сказка добрая, интересная, на русском языке."
        )
        response = openai.chat.completions.create(
            model="gpt-3.5-turbo",
            messages=[{"role": "user", "content": prompt}],
            max_tokens=600,
            temperature=0.7,
        )
        story_text = response.choices[0].message.content.strip()
        if not story_text:
            await update.message.reply_text("❌ Не удалось сгенерировать текст.")
            return ConversationHandler.END

        await update.message.reply_text(f"📖 Сказка:\n\n{story_text}")

        # ---- Озвучка ----
        await update.message.reply_text("🔊 Озвучиваю...")
        audio_gen = eleven_client.text_to_speech.convert(
            voice_id=voice_id,
            text=story_text,
            model_id="eleven_multilingual_v2",
            output_format="mp3_44100_128",
        )
        audio_bytes = b"".join(audio_gen)

        # ---- Фоновая музыка (если всё есть) ----
        if PYDUB_AVAILABLE and FFMPEG_AVAILABLE and os.path.exists("background.mp3"):
            try:
                temp_voice = "temp_voice.mp3"
                with open(temp_voice, "wb") as f:
                    f.write(audio_bytes)
                voice_audio = AudioSegment.from_mp3(temp_voice)
                bg_audio = AudioSegment.from_mp3("background.mp3")
                bg_audio = bg_audio[:len(voice_audio)]
                bg_audio = bg_audio - 12
                mixed = voice_audio.overlay(bg_audio)
                mixed.export("temp_mixed.mp3", format="mp3")
                with open("temp_mixed.mp3", "rb") as f:
                    audio_bytes = f.read()
                os.remove(temp_voice)
                os.remove("temp_mixed.mp3")
            except Exception:
                pass

        # ---- Сохраняем аудио ----
        os.makedirs("stories_audio", exist_ok=True)
        audio_filename = f"stories_audio/{update.effective_user.id}_{datetime.now().strftime('%Y%m%d%H%M%S')}.mp3"
        with open(audio_filename, "wb") as f:
            f.write(audio_bytes)

        save_story(
            user_id=update.effective_user.id,
            name=name,
            topic=topic,
            length=length,
            moral=moral,
            story_text=story_text,
            audio_path=audio_filename
        )

        await update.message.reply_audio(
            audio_bytes,
            caption=f"🎧 Сказка для {name} на тему «{topic}» готова!"
        )
        return ConversationHandler.END

    except Exception as e:
        await update.message.reply_text(f"❌ Ошибка: {e}")
        return ConversationHandler.END

async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("Генерация отменена.")
    return ConversationHandler.END

# ---- Главная ----
def main():
    app = Application.builder().token(config.TELEGRAM_BOT_TOKEN).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("voice", voice))
    app.add_handler(CommandHandler("set_voice", set_voice))
    app.add_handler(CommandHandler("my_stories", my_stories))

    app.add_handler(MessageHandler(filters.Regex('|'.join(VOICES.keys())), handle_global_voice_choice))

    story_conv = ConversationHandler(
        entry_points=[CommandHandler("story", story_start)],
        states={
            NAME: [MessageHandler(filters.TEXT & ~filters.COMMAND, story_name)],
            TOPIC: [MessageHandler(filters.TEXT & ~filters.COMMAND, story_topic)],
            LENGTH: [MessageHandler(filters.TEXT & ~filters.COMMAND, story_length)],
            MORAL: [MessageHandler(filters.TEXT & ~filters.COMMAND, story_moral)],
            VOICE: [MessageHandler(filters.TEXT & ~filters.COMMAND, story_voice)],
        },
        fallbacks=[CommandHandler("cancel", cancel)],
    )
    app.add_handler(story_conv)

    print("🤖 Бот запущен...")
    app.run_polling()

if __name__ == "__main__":
    main()
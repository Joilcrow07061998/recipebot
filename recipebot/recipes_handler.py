import asyncio
import random
import aiohttp
from googletrans import Translator
from aiogram import Router, types, F
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

router = Router()

#  FSM
class RecipeSearch(StatesGroup):
    waiting_for_category = State()
    waiting_for_recipe_select = State()

def smart_truncate(text, max_len=1000):
    if len(text) <= max_len:
        return text
    truncated = text[:max_len]
    last_period = max(truncated.rfind('.'), truncated.rfind('?'), truncated.rfind('!'))
    if last_period > 0:
        return truncated[:last_period + 1] + "\n\n... (продолжение в следующем сообщении)"
    last_space = truncated.rfind(' ')
    if last_space > 0:
        return truncated[:last_space] + "\n\n... (продолжение в следующем сообщении)"
    return truncated + "\n... (оборвано)"

#  /START С КНОПКАМИ
@router.message(Command("start"))
async def cmd_start(message: types.Message):
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🍽 Найти 3 рецепта", callback_data="quick_3")],
        [InlineKeyboardButton(text="🍽 Найти 5 рецептов", callback_data="quick_5")],
    ])
    await message.answer(
        "🍳 Привет! Я бот для поиска рецептов.\n\n"
        "Нажми на кнопку, чтобы начать:\n"
        "Или напиши команду вручную:\n"
        "/category_search_random количество",
        reply_markup=keyboard
    )

# КНОПКИ БЫСТРОГО СТАРТА
@router.callback_query(F.data.startswith("quick_"))
async def quick_search(callback: types.CallbackQuery, state: FSMContext):
    number = int(callback.data.split("_")[1])
    await state.set_data({"number_of_recipes": number})

    url = "https://www.themealdb.com/api/json/v1/1/list.php?c=list"
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(url, ssl=False) as response:
                data = await response.json()
                categories = data.get("meals", [])
    except Exception as e:
        await callback.message.edit_text(f"❌ Ошибка загрузки категорий: {e}")
        await callback.answer()
        return

    if not categories:
        await callback.message.edit_text("❌ Категории не найдены.")
        await callback.answer()
        return

    buttons = [
        [InlineKeyboardButton(text=cat["strCategory"], callback_data=cat["strCategory"])]
        for cat in categories
    ]
    keyboard = InlineKeyboardMarkup(inline_keyboard=buttons)

    await callback.message.edit_text("🍽 Выберите категорию:", reply_markup=keyboard)
    await state.set_state(RecipeSearch.waiting_for_category)
    await callback.answer()

#ОСНОВНАЯ КОМАНДА
@router.message(Command("category_search_random"))
async def cmd_category_search(message: types.Message, state: FSMContext):
    args = message.text.split()
    if len(args) < 2 or not args[1].isdigit():
        await message.answer(
            "❌ Укажите количество рецептов.\n"
            "Пример: /category_search_random 3"
        )
        return

    number_of_recipes = int(args[1])
    await state.set_data({"number_of_recipes": number_of_recipes})

    url = "https://www.themealdb.com/api/json/v1/1/list.php?c=list"
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(url, ssl=False) as response:
                data = await response.json()
                categories = data.get("meals", [])
    except Exception as e:
        await message.answer(f"❌ Ошибка загрузки категорий: {e}")
        return

    if not categories:
        await message.answer("❌ Категории не найдены.")
        return

    buttons = [
        [InlineKeyboardButton(text=cat["strCategory"], callback_data=cat["strCategory"])]
        for cat in categories
    ]
    keyboard = InlineKeyboardMarkup(inline_keyboard=buttons)

    await message.answer("🍽 Выберите категорию:", reply_markup=keyboard)
    await state.set_state(RecipeSearch.waiting_for_category)

#  ВЫБОР КАТЕГОРИИ
@router.callback_query(RecipeSearch.waiting_for_category)
async def process_category(callback: types.CallbackQuery, state: FSMContext):
    category = callback.data
    user_data = await state.get_data()
    number_of_recipes = user_data.get("number_of_recipes", 3)

    url = f"https://www.themealdb.com/api/json/v1/1/filter.php?c={category}"

    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(url, ssl=False) as response:
                data = await response.json()
                meals = data.get("meals", [])
    except Exception as e:
        await callback.message.edit_text(f"❌ Ошибка загрузки рецептов: {e}")
        await state.clear()
        return

    if not meals:
        await callback.message.edit_text("❌ В этой категории рецептов пока нет.")
        await state.clear()
        return

    random_meals = random.choices(meals, k=min(number_of_recipes, len(meals)))
    meal_ids = [meal["idMeal"] for meal in random_meals]
    await state.update_data(selected_meal_ids=meal_ids)

    translator = Translator()
    translated_names = []
    for meal in random_meals:
        try:
            translated = translator.translate(meal["strMeal"], dest="ru")
            translated_names.append(translated.text)
        except:
            translated_names.append(meal["strMeal"])

    text = "🍽 Вот что я нашёл:\n\n" + "\n".join([f"• {name}" for name in translated_names])

    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📖 Показать рецепты", callback_data="show_recipes")]
    ])

    await callback.message.edit_text(text, reply_markup=keyboard)
    await state.set_state(RecipeSearch.waiting_for_recipe_select)
    await callback.answer()

#  ПОКАЗ РЕЦЕПТОВ
@router.callback_query(RecipeSearch.waiting_for_recipe_select)
async def process_show_recipes(callback: types.CallbackQuery, state: FSMContext):
    user_data = await state.get_data()
    meal_ids = user_data.get("selected_meal_ids", [])

    if not meal_ids:
        await callback.message.edit_text("❌ Рецепты не найдены. Попробуйте заново.")
        await state.clear()
        return

    translator = Translator()

    async def fetch_meal(meal_id):
        url = f"https://www.themealdb.com/api/json/v1/1/lookup.php?i={meal_id}"
        async with aiohttp.ClientSession() as session:
            async with session.get(url, ssl=False) as response:
                data = await response.json()
                return data.get("meals", [{}])[0]

    tasks = [fetch_meal(meal_id) for meal_id in meal_ids]
    meals = await asyncio.gather(*tasks)

    for meal in meals:
        if not meal:
            continue

        try:
            title_translated = translator.translate(meal.get("strMeal", ""), dest="ru").text
            instructions_translated = translator.translate(meal.get("strInstructions", ""), dest="ru").text
        except:
            title_translated = meal.get("strMeal", "")
            instructions_translated = meal.get("strInstructions", "")

        ingredients = []
        for i in range(1, 21):
            ingredient = meal.get(f"strIngredient{i}")
            measure = meal.get(f"strMeasure{i}")
            if ingredient and ingredient.strip():
                try:
                    ingredient_translated = translator.translate(ingredient, dest="ru").text
                except:
                    ingredient_translated = ingredient
                ingredients.append(f"{ingredient_translated} — {measure}" if measure else ingredient_translated)

        ingredients_text = "\n".join(ingredients) if ingredients else "Ингредиенты не указаны"

        # Формируем полный текст
        full_text = (
            f"🍽 <b>{title_translated}</b>\n\n"
            f"📖 <b>Рецепт:</b>\n{instructions_translated}\n\n"
            f"🛒 <b>Ингредиенты:</b>\n{ingredients_text}"
        )

        # Функция разделения текста на две части (по последней точке)
        def split_text(text, max_len=1000):
            if len(text) <= max_len:
                return [text], False  # Одно сообщение, не обрезано

            first_part = text[:max_len]
            last_period = max(first_part.rfind('.'), first_part.rfind('?'), first_part.rfind('!'))
            if last_period > 0:
                cut_pos = last_period + 1
            else:
                last_space = first_part.rfind(' ')
                cut_pos = last_space if last_space > 0 else max_len

            first = text[:cut_pos].strip()
            second = text[cut_pos:].strip()
            return [first, second], True  # Два сообщения

        # Разделяем текст
        parts, is_split = split_text(full_text, 1000)

        # Отправляем первое сообщение (с картинкой)
        image_url = meal.get("strMealThumb")
        if image_url:
            await callback.message.answer_photo(photo=image_url, caption=parts[0], parse_mode="HTML")
        else:
            await callback.message.answer(parts[0], parse_mode="HTML")

        # Если текст был разделён — отправляем второе сообщение
        if is_split:
            await callback.message.answer(
                f"📌 <b>Продолжение рецепта:</b>\n\n{parts[1]}",
                parse_mode="HTML"
            )
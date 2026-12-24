from aiogram import Router, F
from aiogram.types import Message, CallbackQuery
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from decimal import Decimal
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
from database.repositories import AlertRepository, PortfolioRepository, AssetRepository
from keyboards import Keyboards
from logger import get_logger, log_function_call
from services.portfolio_service import portfolio_service
from utils import parse_decimal, validate_positive_decimal, format_money
from callback_utils import auto_delete_message, safe_callback_answer, cleanup_and_answer

router = Router()
logger = get_logger('alerts')


class AlertState(StatesGroup):
    """Состояния для создания уведомления"""
    waiting_for_target_value = State()
    waiting_for_portfolio_selection = State()
    waiting_for_asset_selection = State()


@router.message(F.text == "🔔 Мои уведомления")
@auto_delete_message(delay=1)
@log_function_call()
async def show_alerts(message: Message):
    """Показывает список уведомлений"""
    user_id = message.from_user.id

    alerts = await AlertRepository.get_user_alerts(user_id)

    if not alerts:
        await message.answer(
            "📭 <b>У вас нет активных уведомлений</b>\n\n"
            "Создайте уведомление для портфеля или актива!\n\n"
            "<i>Сработавшие уведомления исчезают из списка активных</i>",
            reply_markup=Keyboards.get_alerts_empty()
        )
        return

    await message.answer(
        f"🔔 <b>Ваши активные уведомления</b>\n\n"
        f"Всего: {len(alerts)}\n"
        f"<i>Сработавшие уведомления исчезают из списка активных</i>",
        reply_markup=Keyboards.get_alerts_list(alerts)
    )


@router.callback_query(F.data.startswith("more_alerts_"))
@log_function_call()
async def paginate_alerts(callback: CallbackQuery):
    """Пагинация при просмотре списка уведомлений"""
    await callback.answer()

    offset = int(callback.data.replace("more_alerts_", ""))
    user_id = callback.from_user.id

    alerts = await AlertRepository.get_user_alerts(user_id)

    await callback.message.edit_text(
        "🔔 <b>Ваши уведомления:</b>",
        reply_markup=Keyboards.get_alerts_list(alerts, offset=offset)
    )


@router.callback_query(F.data == "new_alert")
@log_function_call()
async def new_alert_start(callback: CallbackQuery, state: FSMContext):
    """Начало создания нового уведомления"""
    await callback.answer()

    user_id = callback.from_user.id
    portfolios = await PortfolioRepository.get_user_portfolios(user_id)

    if not portfolios:
        await callback.message.edit_text(
            "📭 <b>У вас нет портфелей</b>\n\n"
            "Сначала создайте портфель!",
            reply_markup=Keyboards.get_back_button("back_to_alerts")
        )
        return

    buttons = []
    for p in portfolios:
        buttons.append([
            InlineKeyboardButton(
                text=f"📁 {p['name']} ({p['assets_count']} активов)",
                callback_data=f"alert_portfolio_{p['id']}"
            )
        ])

    buttons.append([InlineKeyboardButton(text="↩️ Назад", callback_data="back_to_alerts")])

    keyboard = InlineKeyboardMarkup(inline_keyboard=buttons)

    await callback.message.edit_text(
        "🔔 <b>Создание уведомления</b>\n\n"
        "Выберите портфель:",
        reply_markup=keyboard
    )


@router.callback_query(F.data.startswith("alert_portfolio_"))
@log_function_call()
async def create_portfolio_alert(callback: CallbackQuery, state: FSMContext):
    """Создание уведомления для портфеля"""
    await callback.answer()

    portfolio_id = int(callback.data.replace("alert_portfolio_", ""))
    portfolio = await PortfolioRepository.get(portfolio_id)

    if not portfolio:
        await callback.message.edit_text("❌ Портфель не найден")
        return

    await state.update_data(
        alert_type='portfolio',
        portfolio_id=portfolio_id
    )

    assets = await AssetRepository.get_portfolio_assets(portfolio_id)

    if assets:
        keyboard = InlineKeyboardMarkup(inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="📊 Весь портфель",
                    callback_data=f"alert_target_portfolio_{portfolio_id}"
                ),
                InlineKeyboardButton(
                    text="💎 Конкретный актив",
                    callback_data=f"alert_choose_asset_{portfolio_id}"
                )
            ],
            [InlineKeyboardButton(text="↩️ Назад", callback_data="new_alert")]
        ])

        await callback.message.edit_text(
            f"🔔 <b>Уведомление для портфеля '{portfolio['name']}'</b>\n\n"
            f"Что будем отслеживать?",
            reply_markup=keyboard
        )
    else:
        await show_alert_type_selection(callback, state, 'portfolio', portfolio_id)


@router.callback_query(F.data.startswith("alert_target_portfolio_"))
@log_function_call()
async def alert_target_portfolio(callback: CallbackQuery, state: FSMContext):
    """Выбор цели для портфеля"""
    await callback.answer()

    portfolio_id = int(callback.data.replace("alert_target_portfolio_", ""))
    await state.update_data(
        alert_type='portfolio',
        portfolio_id=portfolio_id
    )
    await show_alert_type_selection(callback, state, 'portfolio', portfolio_id)


@router.callback_query(F.data.startswith("alert_choose_asset_"))
@log_function_call()
async def alert_choose_asset(callback: CallbackQuery, state: FSMContext):
    """Выбор актива для уведомления"""
    await callback.answer()

    portfolio_id = int(callback.data.replace("alert_choose_asset_", ""))
    assets = await AssetRepository.get_portfolio_assets(portfolio_id)

    if not assets:
        await callback.message.edit_text(
            "📭 В портфеле нет активов",
            reply_markup=Keyboards.get_back_button(f"alert_portfolio_{portfolio_id}")
        )
        return

    buttons = []
    for asset in assets[:10]:
        buttons.append([
            InlineKeyboardButton(
                text=f"{asset['symbol']} - {asset['name'][:30]}",
                callback_data=f"alert_asset_{asset['id']}"
            )
        ])

    if len(assets) > 10:
        buttons.append([
            InlineKeyboardButton(
                text="📄 Показать еще",
                callback_data=f"more_assets_alert_{portfolio_id}_10"
            )
        ])

    buttons.append([
        InlineKeyboardButton(
            text="↩️ Назад",
            callback_data=f"alert_portfolio_{portfolio_id}"
        )
    ])

    keyboard = InlineKeyboardMarkup(inline_keyboard=buttons)

    await callback.message.edit_text(
        "🔔 <b>Выберите актив для уведомления:</b>",
        reply_markup=keyboard
    )


@router.callback_query(F.data.startswith("alert_asset_"))
@log_function_call()
async def create_asset_alert(callback: CallbackQuery, state: FSMContext):
    """Создание уведомления для актива"""
    await callback.answer()

    asset_id = int(callback.data.replace("alert_asset_", ""))
    asset = await AssetRepository.get(asset_id)

    if not asset:
        await callback.message.edit_text("❌ Актив не найден")
        return

    await state.update_data(
        alert_type='asset',
        asset_id=asset_id
    )

    await show_alert_type_selection(callback, state, 'asset', asset_id)


@router.callback_query(F.data.startswith("more_assets_alert_"))
@log_function_call()
async def paginate_assets_alert(callback: CallbackQuery):
    """Пагинация при выборе актива для создания уведомления"""
    await callback.answer()

    parts = callback.data.split("_")
    if len(parts) < 5:
        return

    portfolio_id = int(parts[3])
    offset = int(parts[4])

    assets = await AssetRepository.get_portfolio_assets(portfolio_id)
    if not assets:
        return

    next_offset = offset + 10
    current_page_assets = assets[offset:next_offset]

    buttons = []
    for asset in current_page_assets:
        buttons.append([
            InlineKeyboardButton(
                text=f"{asset['symbol']} - {asset['name'][:30]}",
                callback_data=f"alert_asset_{asset['id']}"
            )
        ])

    if len(assets) > next_offset:
        buttons.append([
            InlineKeyboardButton(
                text="📄 Показать еще",
                callback_data=f"more_assets_alert_{portfolio_id}_{next_offset}"
            )
        ])

    buttons.append([
        InlineKeyboardButton(
            text="↩️ Назад",
            callback_data=f"alert_portfolio_{portfolio_id}"
        )
    ])

    keyboard = InlineKeyboardMarkup(inline_keyboard=buttons)

    await callback.message.edit_text(
        f"🔔 <b>Выберите актив для уведомления (Стр. {offset // 10 + 1}):</b>",
        reply_markup=keyboard
    )


async def show_alert_type_selection(callback: CallbackQuery, state: FSMContext,
                                    target_type: str, target_id: int):
    """Показывает выбор типа уведомления"""
    if target_type == 'portfolio':
        portfolio = await PortfolioRepository.get(target_id)
        name = portfolio['name'] if portfolio else f"ID:{target_id}"
        text = f"📊 Портфель: <b>{name}</b>"
    else:
        asset = await AssetRepository.get(target_id)
        name = asset['name'] if asset else f"ID:{target_id}"
        symbol = asset['symbol'] if asset else ""
        text = f"💎 Актив: <b>{name}</b> ({symbol})"

    await callback.message.edit_text(
        f"🔔 <b>Тип уведомления</b>\n\n"
        f"{text}\n\n"
        f"Выберите условие:",
        reply_markup=Keyboards.get_alert_type_selection(target_type, target_id)
    )


ALERT_VALUE_UNAVAILABLE = (
    "⚠️ Для уведомления нужна рыночная цена. "
    "Для уведомления по портфелю все позиции должны иметь цену в одной валюте."
)


async def _alert_reference(data: dict, condition: str, user_id: int) -> tuple[Decimal, str] | None:
    if data['alert_type'] == 'portfolio':
        portfolio_id = data['portfolio_id']
        portfolio = await PortfolioRepository.get(portfolio_id)
        if not portfolio or portfolio['user_id'] != user_id:
            return None
        valuation = await portfolio_service.get_valuation(portfolio_id)
        if not valuation or not valuation.currency or not valuation.has_market_quote:
            return None
        value = valuation.total_value if condition == 'price' else valuation.total_profit_percent
        return value, valuation.currency

    asset = await AssetRepository.get(data['asset_id'])
    if not asset:
        return None
    portfolio = await PortfolioRepository.get(asset['portfolio_id'])
    if not portfolio or portfolio['user_id'] != user_id:
        return None
    valuation = await portfolio_service.get_position_valuation(asset)
    if not valuation.has_market_quote:
        return None
    value = valuation.market_price if condition == 'price' else valuation.profit_percent
    return value, valuation.currency


@router.callback_query(F.data.startswith("alert_type_"))
@log_function_call()
async def select_alert_type(callback: CallbackQuery, state: FSMContext):
    """Выбор типа уведомления"""
    await callback.answer()

    parts = callback.data.replace("alert_type_", "").split("_")

    if len(parts) < 3:
        await callback.message.edit_text("❌ Ошибка формата данных")
        return

    condition_type = parts[0]
    direction = parts[1]
    target_id = int(parts[2])

    await state.update_data(
        condition_type=condition_type,
        direction=direction,
        last_bot_msg_id=callback.message.message_id
    )
    await state.set_state(AlertState.waiting_for_target_value)

    data = await state.get_data()
    back_callback = f"back_to_{data['alert_type']}_{target_id}"
    reference = await _alert_reference(data, condition_type, callback.from_user.id)
    if reference is None:
        await callback.message.edit_text(
            ALERT_VALUE_UNAVAILABLE,
            reply_markup=Keyboards.get_cancel_keyboard(callback_data=back_callback),
        )
        return

    current_value, currency = reference
    if condition_type == 'percent':
        hint = f"Введите желаемый процент изменения (текущее: {current_value:+.2f}%)."
    else:
        hint = f"Введите желаемую цену или стоимость (текущая: {format_money(current_value, currency)})."

    await callback.message.edit_text(
        f"🎯 <b>Установка цели</b>\n\n"
        f"{hint}",
        reply_markup=Keyboards.get_cancel_keyboard(callback_data=back_callback)
    )


@router.message(AlertState.waiting_for_target_value)
@log_function_call()
async def process_alert_target(message: Message, state: FSMContext):
    """Обработка целевого значения"""
    raw_text = message.text.strip()
    logger.info(f"🎯 Пользователь ввел цель: '{raw_text}'")

    target_text = raw_text.replace('%', '').strip()

    data = await state.get_data()
    condition_type = data['condition_type']
    direction = data['direction']
    user_id = message.from_user.id

    target_id = data.get('portfolio_id') if data.get('alert_type') == 'portfolio' else data.get('asset_id')
    back_callback = f"back_to_{data['alert_type']}_{target_id}"

    if condition_type == 'percent':
        target_value = parse_decimal(target_text)

        if target_value is None:
            await cleanup_and_answer(
                message,
                state,
                "❌ Неверный формат процента.\n\n"
                "Примеры правильного ввода:\n"
                "• 10\n"
                "• 5.5\n"
                "• 5,5\n"
                "• 10%",
                reply_markup=Keyboards.get_cancel_keyboard(callback_data=back_callback)
            )
            return

        if target_value < 0:
            target_value = abs(target_value)
            await cleanup_and_answer(
                message,
                state,
                f"⚠️ Процент преобразован в положительное значение: {target_value}%\n"
                f"Направление '{direction}' определяет логику срабатывания."
            )

        if target_value == 0:
            await cleanup_and_answer(
                message,
                state,
                "❌ Процент не может быть равен 0.\n"
                "Установите ненулевое значение.",
                reply_markup=Keyboards.get_cancel_keyboard(callback_data=back_callback)
            )
            return

        if target_value > 1000:
            await cleanup_and_answer(
                message,
                state,
                f"❌ Слишком большой процент (макс. 1000%).\n"
                f"Вы ввели: {target_value}%",
                reply_markup=Keyboards.get_cancel_keyboard(callback_data=back_callback)
            )
            return
    else:
        target_value = parse_decimal(target_text)
        logger.info(f"🎯 Распознанная цена цели: {target_value}")

        if not validate_positive_decimal(target_value):
            await cleanup_and_answer(
                message,
                state,
                "❌ Некорректная цена.\n\n"
                "Примеры правильного ввода:\n"
                "• 100\n"
                "• 1 500.50\n"
                "• 2,500.75\n"
                "• 1.000,00",
                reply_markup=Keyboards.get_cancel_keyboard(callback_data=back_callback)
            )
            return

    reference = await _alert_reference(data, condition_type, message.from_user.id)
    if reference is None:
        await cleanup_and_answer(
            message, state, ALERT_VALUE_UNAVAILABLE,
            reply_markup=Keyboards.get_cancel_keyboard(callback_data=back_callback),
        )
        return
    current_value, currency = reference

    if current_value is not None:
        if condition_type == 'price':
            if direction == 'up' and target_value <= current_value:
                await cleanup_and_answer(
                    message,
                    state,
                    f"⚠️ <b>Ошибка в уведомлении!</b>\n\n"
                    f"📈 Направление: <b>ВЫШЕ</b>\n"
                    f"💰 Текущая цена: <b>{format_money(current_value, currency)}</b>\n"
                    f"🎯 Ваша цель: <b>{format_money(target_value, currency)}</b>\n\n"
                    f"❌ Цель должна быть <b>ВЫШЕ</b> текущей цены!\n"
                    f"<i>Укажите цену больше {format_money(current_value, currency)}</i>",
                    reply_markup=Keyboards.get_cancel_keyboard(callback_data=back_callback)
                )
                return

            if direction == 'down' and target_value >= current_value:
                await cleanup_and_answer(
                    message,
                    state,
                    f"⚠️ <b>Ошибка в уведомлении!</b>\n\n"
                    f"📉 Направление: <b>НИЖЕ</b>\n"
                    f"💰 Текущая цена: <b>{format_money(current_value, currency)}</b>\n"
                    f"🎯 Ваша цель: <b>{format_money(target_value, currency)}</b>\n\n"
                    f"❌ Цель должна быть <b>НИЖЕ</b> текущей цены!\n"
                    f"<i>Укажите цену меньше {format_money(current_value, currency)}</i>",
                    reply_markup=Keyboards.get_cancel_keyboard(callback_data=back_callback)
                )
                return

        else:
            if direction == 'up' and current_value >= target_value:
                await cleanup_and_answer(
                    message,
                    state,
                    f"⚠️ <b>Ошибка в уведомлении!</b>\n\n"
                    f"📈 Направление: <b>ВЫШЕ</b>\n"
                    f"📊 Текущее изменение: <b>{float(current_value):+.2f}%</b>\n"
                    f"🎯 Ваша цель: <b>+{float(target_value):.1f}%</b>\n\n"
                    f"❌ Цель должна быть <b>ВЫШЕ</b> текущего изменения!\n"
                    f"<i>Укажите процент больше {float(current_value):+.2f}%</i>",
                    reply_markup=Keyboards.get_cancel_keyboard(callback_data=back_callback)
                )
                return

            if direction == 'down' and current_value <= -target_value:
                await cleanup_and_answer(
                    message,
                    state,
                    f"⚠️ <b>Ошибка в уведомлении!</b>\n\n"
                    f"📉 Направление: <b>НИЖЕ</b>\n"
                    f"📊 Текущее изменение: <b>{float(current_value):+.2f}%</b>\n"
                    f"🎯 Ваша цель: <b>-{float(target_value):.1f}%</b>\n\n"
                    f"❌ Цель должна быть <b>НИЖЕ</b> текущего изменения!\n"
                    f"<i>Укажите процент больше по модулю</i>",
                    reply_markup=Keyboards.get_cancel_keyboard(callback_data=back_callback)
                )
                return

    alert_id = None

    try:
        if data['alert_type'] == 'portfolio':
            alert_id = await AlertRepository.create_portfolio_alert(
                user_id=user_id,
                portfolio_id=data['portfolio_id'],
                condition_type=condition_type,
                direction=direction,
                target_value=target_value,
                currency=currency if condition_type == 'price' else None,
            )
        else:
            alert_id = await AlertRepository.create_asset_alert(
                user_id=user_id,
                asset_id=data['asset_id'],
                condition_type=condition_type,
                direction=direction,
                target_value=target_value,
                currency=currency if condition_type == 'price' else None,
            )
    except Exception as e:
        logger.error(f"Ошибка создания уведомления: {e}")
        await cleanup_and_answer(
            message,
            state,
            "❌ Ошибка создания уведомления. Попробуйте позже.",
            reply_markup=Keyboards.get_main_menu()
        )
        await state.clear()
        return

    await state.clear()

    if alert_id:
        direction_text = "выше" if direction == 'up' else "ниже"

        if condition_type == 'percent':
            if direction == 'up':
                target_display = f"+{target_value:.1f}%"
            else:
                target_display = f"-{target_value:.1f}%"
        else:
            target_display = format_money(target_value, currency)

        await cleanup_and_answer(
            message,
            state,
            f"✅ <b>Уведомление #{alert_id} создано!</b>\n\n"
            f"🎯 Цель: {direction_text} {target_display}\n\n"
            f"Я уведомлю вас при достижении цели!",
            reply_markup=Keyboards.get_main_menu()
        )
    else:
        await cleanup_and_answer(
            message,
            state,
            "❌ Ошибка создания уведомления",
            reply_markup=Keyboards.get_main_menu()
        )


@router.callback_query(F.data.startswith("view_alert_"))
@log_function_call()
async def view_alert(callback: CallbackQuery):
    """Просмотр уведомления"""
    await callback.answer()

    alert_id = int(callback.data.replace("view_alert_", ""))
    alert = await AlertRepository.get(alert_id, callback.from_user.id)

    if not alert:
        await callback.message.edit_text("❌ Уведомление не найдено")
        return

    direction_icon = "📈" if alert['direction'] == 'up' else "📉"
    direction_text = "выше" if alert['direction'] == 'up' else "ниже"

    if alert['condition_type'] == 'price':
        currency = alert['target_currency'] or 'RUB'
        target_display = format_money(alert['target_value'], currency)
        current_display = (
            format_money(alert['current_value'], currency)
            if alert['current_value'] is not None else "нет данных"
        )
    else:
        target_display = f"{float(alert['target_value']):+.1f}%"
        current_display = f"{float(alert['current_value']):+.1f}%" if alert['current_value'] else "нет данных"

    created = alert['created_at'].strftime('%d.%m.%Y %H:%M') if alert['created_at'] else "неизвестно"

    if alert['alert_type'] == 'portfolio':
        target_name = alert.get('portfolio_name', f"Портфель ID:{alert['portfolio_id']}")
        text = f"""
🔔 <b>Активное уведомление #{alert['id']}</b>

📊 Объект: <b>{target_name}</b>
{direction_icon} Условие: {direction_text} {target_display}
💰 Текущее значение: {current_display}

📅 Создано: {created}

<i>После срабатывания уведомление исчезнет из списка активных</i>
        """
    else:
        target_name = alert.get('asset_name', alert.get('asset_symbol', f"Актив ID:{alert['asset_id']}"))
        symbol = alert.get('asset_symbol', '')
        text = f"""
🔔 <b>Активное уведомление #{alert['id']}</b>

💎 Актив: <b>{target_name}</b> ({symbol})
{direction_icon} Условие: {direction_text} {target_display}
💰 Текущее значение: {current_display}

📅 Создано: {created}

<i>После срабатывания уведомление исчезнет из списка активных</i>
        """

    await callback.message.edit_text(
        text,
        reply_markup=Keyboards.get_alert_actions(alert_id)
    )


@router.callback_query(F.data.startswith("delete_alert_"))
@log_function_call()
async def delete_alert(callback: CallbackQuery):
    """Удаление уведомления"""
    await callback.answer()

    alert_id = int(callback.data.replace("delete_alert_", ""))

    if await AlertRepository.delete(alert_id, callback.from_user.id):
        await callback.message.edit_text(
            "🗑️ <b>Уведомление удалено</b>",
            reply_markup=Keyboards.get_back_button("back_to_alerts")
        )
    else:
        await callback.message.edit_text(
            "❌ Уведомление недоступно для удаления или уже отправляется.",
            reply_markup=Keyboards.get_back_button("back_to_alerts")
        )


@router.callback_query(F.data == "back_to_alerts")
@log_function_call()
async def back_to_alerts(callback: CallbackQuery):
    """Возврат к списку уведомлений"""
    await callback.answer()

    user_id = callback.from_user.id
    alerts = await AlertRepository.get_user_alerts(user_id)

    await callback.message.edit_text(
        "🔔 <b>Ваши уведомления:</b>",
        reply_markup=Keyboards.get_alerts_list(alerts)
    )


@router.callback_query(F.data.startswith("back_to_portfolio_"))
@log_function_call()
async def back_to_portfolio_alert(callback: CallbackQuery, state: FSMContext):
    """Возврат назад при настройке уведомления на портфель"""
    portfolio_id = callback.data.replace("back_to_portfolio_", "")
    new_callback = callback.model_copy(update={"data": f"alert_portfolio_{portfolio_id}"})
    await create_portfolio_alert(new_callback, state)


@router.callback_query(F.data.startswith("back_to_asset_"))
@log_function_call()
async def back_to_asset_alert(callback: CallbackQuery, state: FSMContext):
    """Возврат назад при настройке уведомления на конкретный актив"""
    asset_id = int(callback.data.replace("back_to_asset_", ""))
    asset = await AssetRepository.get(asset_id)

    if asset:
        new_callback = callback.model_copy(update={"data": f"alert_choose_asset_{asset['portfolio_id']}"})
        await alert_choose_asset(new_callback, state)
    else:
        await new_alert_start(callback, state)

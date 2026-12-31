from aiogram.fsm.state import State, StatesGroup


class Mailing(StatesGroup):
    content = State()
    media = State()
    description = State()
    url_buttons = State()
    track_buttons = State()
    audience = State()
    audience_products = State()
    audience_days = State()


class LinkStates(StatesGroup):
    waiting_for_name = State()
    waiting_for_edit_name = State()


class AdminManagement(StatesGroup):
    waiting_for_admin_username = State()
    waiting_for_admin_id = State()
    waiting_for_admin_removal = State()


class LoyaltySettings(StatesGroup):
    welcome_bonus = State()
    cashback_percent = State()
    edit_reward = State()
    support_username = State()
    gift_message = State()


class PromoMenu(StatesGroup):
    title = State()
    price = State()
    photo = State()
    edit_title = State()
    edit_price = State()
    edit_photo = State()
    edit_sort = State()


class SpotsAdmin(StatesGroup):
    name = State()
    address = State()
    maps_url = State()
    photo = State()
    edit_name = State()
    edit_address = State()
    edit_maps = State()
    edit_photo = State()
    edit_sort = State()


class ClientAdmin(StatesGroup):
    search = State()
    gift_amount = State()
    gift_text = State()
    cashback_percent = State()
    filter_product = State()
    edit_first_name = State()
    edit_last_name = State()
    edit_birthday = State()

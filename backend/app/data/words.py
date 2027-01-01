"""Word bank of the games: topic → tier (1 beginner, 2 pre-intermediate, 3 intermediate and up) → «english=русский».
Written for One English; single words only, letters a–z."""

RAW = {
    "Food": {
        1: "bread=хлеб apple=яблоко milk=молоко rice=рис cheese=сыр egg=яйцо tea=чай water=вода meat=мясо fish=рыба soup=суп cake=торт juice=сок sugar=сахар salt=соль butter=масло",
        2: "breakfast=завтрак dinner=ужин lunch=обед kitchen=кухня pepper=перец onion=лук carrot=морковь potato=картофель chicken=курица honey=мёд flour=мука salad=салат dessert=десерт tasty=вкусный hungry=голодный thirsty=жаждущий",
        3: "cuisine=кухня ingredient=ингредиент recipe=рецепт flavour=вкус spicy=острый bitter=горький roast=жарить boil=варить portion=порция beverage=напиток seafood=морепродукты nutrition=питание appetite=аппетит crispy=хрустящий",
    },
    "Family": {
        1: "mother=мама father=папа sister=сестра brother=брат son=сын baby=малыш friend=друг family=семья aunt=тётя uncle=дядя girl=девочка boy=мальчик",
        2: "daughter=дочь husband=муж wife=жена cousin=кузен parents=родители nephew=племянник niece=племянница neighbour=сосед relative=родственник couple=пара twins=близнецы wedding=свадьба",
        3: "ancestor=предок sibling=брат/сестра spouse=супруг generation=поколение childhood=детство upbringing=воспитание guardian=опекун heritage=наследие adopt=усыновить fiance=жених",
    },
    "Home": {
        1: "house=дом room=комната door=дверь window=окно table=стол chair=стул bed=кровать lamp=лампа wall=стена floor=пол key=ключ clock=часы",
        2: "bedroom=спальня bathroom=ванная garden=сад stairs=лестница mirror=зеркало carpet=ковёр shelf=полка fridge=холодильник curtain=штора pillow=подушка blanket=одеяло roof=крыша",
        3: "furniture=мебель ceiling=потолок basement=подвал attic=чердак landlord=арендодатель tenant=жилец cosy=уютный spacious=просторный wardrobe=шкаф appliance=прибор",
    },
    "School": {
        1: "book=книга pen=ручка pencil=карандаш school=школа teacher=учитель lesson=урок desk=парта bag=сумка class=класс test=тест word=слово page=страница",
        2: "homework=домашка student=ученик subject=предмет break=перемена library=библиотека answer=ответ question=вопрос mistake=ошибка explain=объяснять repeat=повторять learn=учить exam=экзамен",
        3: "knowledge=знание education=образование research=исследование essay=эссе lecture=лекция degree=степень grade=оценка attend=посещать revise=повторять deadline=срок",
    },
    "Weather": {
        1: "sun=солнце rain=дождь snow=снег wind=ветер cold=холодный hot=жаркий warm=тёплый sky=небо cloud=облако ice=лёд",
        2: "weather=погода cloudy=облачно sunny=солнечно windy=ветрено storm=буря fog=туман season=сезон spring=весна summer=лето autumn=осень winter=зима",
        3: "forecast=прогноз thunder=гром lightning=молния humid=влажный drought=засуха breeze=ветерок freezing=морозно shower=ливень climate=климат",
    },
    "City": {
        1: "city=город street=улица shop=магазин park=парк bus=автобус car=машина road=дорога bank=банк cafe=кафе train=поезд",
        2: "bridge=мост square=площадь station=вокзал airport=аэропорт museum=музей market=рынок corner=угол traffic=движение cheap=дешёвый expensive=дорогой crowded=людный",
        3: "suburb=пригород pavement=тротуар district=район pedestrian=пешеход crossroads=перекрёсток skyscraper=небоскрёб commute=ездить downtown=центр landmark=достопримечательность",
    },
    "Actions": {
        1: "go=идти run=бежать eat=есть drink=пить sleep=спать read=читать write=писать play=играть swim=плавать sing=петь jump=прыгать open=открывать",
        2: "travel=путешествовать forget=забывать remember=помнить choose=выбирать borrow=одалживать arrive=прибывать invite=приглашать decide=решать usually=обычно always=всегда never=никогда",
        3: "achieve=достигать improve=улучшать persuade=убеждать postpone=откладывать complain=жаловаться suggest=предлагать refuse=отказываться manage=справляться",
    },
    "Animals": {
        1: "cat=кошка dog=собака bird=птица horse=лошадь cow=корова sheep=овца duck=утка lion=лев bear=медведь wolf=волк fox=лиса mouse=мышь",
        2: "rabbit=кролик monkey=обезьяна tiger=тигр camel=верблюд eagle=орёл snake=змея turtle=черепаха whale=кит goat=коза donkey=осёл",
        3: "mammal=млекопитающее predator=хищник species=вид habitat=среда squirrel=белка hedgehog=ёж dolphin=дельфин insect=насекомое feather=перо",
    },
}


def _parse(s: str) -> list[tuple[str, str]]:
    return [tuple(x.split("=", 1)) for x in s.split()]


WORDS: list[dict] = [{"topic": topic, "tier": tier, "en": en, "ru": ru}
                     for topic, tiers in RAW.items() for tier, s in tiers.items() for en, ru in _parse(s)]

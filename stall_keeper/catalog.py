"""Menu catalog for the Pasar Malam (night-market) stall.

Descriptions are deliberately long: in v1 the full catalog is returned by
every ``get_menu()`` call and re-enters the model context each turn, which
is the wasted-tokens issue the traces are meant to expose.  v2 only ever
sends the name+price summary.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class MenuItem:
    name: str
    price_idr: int
    stock: int
    description: str


CATALOG: tuple[MenuItem, ...] = (
    MenuItem(
        "Sate Sapi Premium", 35000, 40,
        "Skewers of marinated premium beef grilled over coconut-shell "
        "charcoal, brushed with sweet soy glaze and served with peanut "
        "sauce, sliced shallots, bird's-eye chili, and a wedge of lime. "
        "Our best seller since the stall opened; the beef is marinated "
        "overnight in coriander, garlic, galangal, and palm sugar.",
    ),
    MenuItem(
        "Sate Ayam Madura", 25000, 60,
        "Classic Madura-style chicken satay: tender thigh meat marinated "
        "in turmeric and candlenut, charcoal-grilled and coated in a "
        "thick peanut sauce with kecap manis, fried shallots, and lontong "
        "rice cake on request. Mildly sweet, smoky, and kid-friendly.",
    ),
    MenuItem(
        "Nasi Goreng Spesial", 30000, 50,
        "Wok-tossed fried rice with egg, shredded chicken, prawns, peas, "
        "and spring onion, seasoned with shrimp paste, sweet soy, and "
        "white pepper. Topped with a fried egg, prawn crackers, pickled "
        "cucumber, and sambal on the side. Cooked to order over high heat "
        "for that smoky wok hei aroma.",
    ),
    MenuItem(
        "Mie Goreng Jawa", 28000, 45,
        "Javanese-style fried noodles with cabbage, mustard greens, egg, "
        "and sliced chicken in a sweet-savoury soy sauce, finished with "
        "crispy shallots and celery leaves. Slightly sweet, gently "
        "spiced, and served with pickles and crackers.",
    ),
    MenuItem(
        "Bakso Sapi Urat", 22000, 70,
        "Beef tendon meatballs in a clear, peppery broth with rice "
        "noodles, bean sprouts, fried wontons, and celery. The meatballs "
        "are made fresh every afternoon from coarsely ground beef so they "
        "stay springy and meaty. Add sambal and sweet soy to taste.",
    ),
    MenuItem(
        "Ayam Bakar Madu", 32000, 35,
        "Honey-glazed grilled chicken, first simmered in coconut milk "
        "and spices, then grilled and basted with honey and sweet soy "
        "until the skin caramelises. Served with steamed rice, lalapan "
        "raw vegetables, and sambal terasi.",
    ),
    MenuItem(
        "Es Teh Manis", 8000, 120,
        "Sweet iced tea brewed from jasmine tea leaves, sweetened with "
        "cane sugar and poured over crushed ice. The classic night-market "
        "drink: fragrant, refreshing, and not overly sweet.",
    ),
    MenuItem(
        "Es Jeruk Peras", 12000, 80,
        "Freshly squeezed orange juice over ice, made from local oranges "
        "squeezed to order with just a little sugar. Bright, tangy, and "
        "the best antidote to a spicy sambal.",
    ),
    MenuItem(
        "Kerupuk Udang", 5000, 200,
        "Prawn crackers, deep-fried fresh each evening so they stay "
        "crisp and light. Sold per pack; pairs with everything on the "
        "menu, especially nasi goreng and bakso.",
    ),
    MenuItem(
        "Jagung Bakar Keju", 15000, 55,
        "Charcoal-grilled corn on the cob brushed with butter and "
        "sprinkled with grated cheese and a pinch of chili powder. "
        "Sweet, smoky, and easy to eat while walking the market.",
    ),
    MenuItem(
        "Martabak Manis Cokelat", 40000, 25,
        "Thick sweet pancake filled with chocolate sprinkles, crushed "
        "peanuts, condensed milk, and butter, folded and cut into "
        "squares. Rich and fluffy, best shared between two or three "
        "people as dessert.",
    ),
    MenuItem(
        "Kopi Tubruk Robusta", 10000, 90,
        "Traditional tubruk coffee: finely ground robusta stirred "
        "directly into hot water with sugar, left to settle before "
        "drinking. Strong, earthy, and unfiltered, the way it is served "
        "at roadside stalls across Java.",
    ),
)

BY_NAME: dict[str, MenuItem] = {item.name: item for item in CATALOG}

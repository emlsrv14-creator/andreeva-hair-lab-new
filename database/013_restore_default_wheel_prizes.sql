-- Restore the original 12 prize sectors only when the new wheel table is empty.
-- Existing administrator-configured prizes are never overwritten.
INSERT INTO wheel_prizes (title, description, color, weight, is_active, max_wins, sort_order)
SELECT seed.title, seed.description, seed.color, seed.weight, TRUE, NULL, seed.sort_order
FROM (VALUES
  ('Купон на 500 ₽', 'ЗОЛОТО500', '#241A30', 12::numeric, 1),
  ('Купон на 1 000 ₽', 'ЛЕПЕСТОК1000', '#30213D', 6::numeric, 2),
  ('Холодный уход', 'ШЁЛК', '#3B2A4B', 12::numeric, 3),
  ('Скидка 10%', 'КОМЕТА10', '#49365A', 12::numeric, 4),
  ('Скидка 15%', 'ЖЕМЧУГ15', '#241A30', 7::numeric, 5),
  ('Скидка 20%', 'МАГИЯ20', '#30213D', 6::numeric, 6),
  ('Бесплатная услуга', 'FREE_SERVICE', '#3B2A4B', 1::numeric, 7),
  ('Шампунь Tefia', 'TEFIA_SHAMPOO', '#49365A', 6::numeric, 8),
  ('Маска Tefia', 'TEFIA_MASK', '#241A30', 6::numeric, 9),
  ('Расчёска Zinger', 'ZINGER_COMB', '#30213D', 10::numeric, 10),
  ('Набор резинок', 'HAIR_TIES', '#3B2A4B', 13::numeric, 11),
  ('Скидка 5%', 'DISCOUNT5', '#49365A', 9::numeric, 12)
) AS seed(title, description, color, weight, sort_order)
WHERE NOT EXISTS (SELECT 1 FROM wheel_prizes);

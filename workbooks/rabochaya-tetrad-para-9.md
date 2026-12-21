# Навигация: QStackedWidget, кнопка «Назад», заголовки

Алыев Гусейн Саххат Оглы · 3ИП-1-24 · Вариант 15 · Мир рыбалки

[Заполненная тетрадь](RT_ПП02_Пара9_Алыев.docx)

```python
self.stacked_widget = QStackedWidget()
self.catalog_page = QWidget()
self.product_page = QWidget()
self.orders_page = QWidget()
```

![Код 1](../screenshots/para-9/screenshot_9_01_code.png)

При входе менеджера открыт каталог из 31 модели. На странице 0 кнопка «Назад» недоступна. По запросу «Берег» остались три модели.

![Задание 1](../screenshots/para-9/screenshot_9_01.png)

```python
for page in (self.catalog_page, self.product_page, self.orders_page):
    self.stacked_widget.addWidget(page)
outer.addWidget(self.stacked_widget, 1)
```

![Код 2](../screenshots/para-9/screenshot_9_02_code.png)

Из каталога открыл карточку спиннинга, затем нажал «Все заказы». На третьей странице видны номера, даты и статусы 15 заказов.

![Задание 2](../screenshots/para-9/screenshot_9_02.png)

```python
def go_back(self):
    current_index = self.stacked_widget.currentIndex()
    if current_index > 0:
        self.switch_page(current_index - 1)
```

![Код 3](../screenshots/para-9/screenshot_9_03_code.png)

Первое нажатие вернуло карточку спиннинга с остатками 23, 28 и 9 шт. Второе вернуло каталог. Запрос «Берег» и три найденные модели сохранились.

![Задание 3](../screenshots/para-9/screenshot_9_03.png)

```python
def update_title(self, index):
    title = ('Каталог', 'Карточка товара', 'Заказы')[index]
    self.setWindowTitle(f'Мир рыбалки — {title}')
    self.page_title.setText(title)
    self.back_button.setEnabled(index > 0)
```

![Код 4](../screenshots/para-9/screenshot_9_04_code.png)

При переходе из карточки лески к списку заказов надпись «Карточка товара» сменилась на «Заказы». Заголовок окна меняется вместе с надписью.

![Задание 4](../screenshots/para-9/screenshot_9_04.png)

Вернулся в каталог и открыл «Реку». В таблице показаны остатки новой модели. Их сумма 26 + 7 + 12 = 45 шт. совпадает с карточкой.

![Задание 5](../screenshots/para-9/screenshot_9_05.png)

**Что такое QStackedWidget?** Контейнер Qt, который хранит несколько страниц и показывает одну из них.

**Как добавить страницу в QStackedWidget?** Создать QWidget с разметкой и вызвать stacked_widget.addWidget(page).

**Как переключить страницу?** Передать индекс в setCurrentIndex(). В проекте switch_page также проверяет доступ к заказам.

**Как реализовать кнопку «Назад»?** Получить currentIndex() и при положительном индексе перейти на страницу с индексом на единицу меньше.

**Как установить заголовок окна?** Вызвать self.setWindowTitle('Мир рыбалки — Каталог').

**Как менять заголовок при переключении?** Связать сигнал currentChanged с update_title. Метод выбирает название по индексу.

**Зачем нужна навигация?** Пользователь открывает товар и возвращается к прежней выборке без повторного поиска.

**Что будет, если current_index = 0 и нажать «Назад»?** Перехода нет. Кнопка выключена, а в go_back есть проверка индекса.

**Как проверить навигацию?** Пройти путь 0 → 1 → 2 → 1 → 0. На каждом шаге сверить заголовок, на последнем проверить фильтр.

**Что вы выложите в GitHub после этой пары?** Код навигации и таблиц, тесты переходов, тетрадь и снимки страниц приложения.

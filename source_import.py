"""Чтение одной публичной карточки 100points без исполнения удалённого JavaScript."""

import html
from html.parser import HTMLParser
import json
from pathlib import PurePosixPath
import re
import time
from urllib.parse import unquote, urljoin, urlsplit

import httpx

BASE = 'https://100points.ru/bank/ege/informatics/'
ALLOWED_HOSTS = {'100points.ru', 's3-bank.100points.ru', 'storage.yandexcloud.net'}
MAX_FILE = 20 * 1024 * 1024
MAX_TOTAL = 60 * 1024 * 1024
MAX_ASSETS = 12


class ImportProblem(ValueError):
    """Понятная ошибка чтения или несовместимого формата источника."""


def canonical_task_url(value):
    value = str(value).strip()
    if re.fullmatch(r'\d{1,9}', value):
        return BASE + f'task-{int(value)}/'
    parts = urlsplit(value)
    if (
        parts.scheme != 'https'
        or parts.hostname != '100points.ru'
        or parts.port not in (None, 443)
        or parts.username
        or parts.password
    ):
        raise ImportProblem('Укажите HTTPS-ссылку на задание 100points.ru или его цифровой ID.')
    match = re.fullmatch(r'/bank/ege/informatics/task-(\d{1,9})/?', parts.path)
    if not match:
        raise ImportProblem(
            'Нужна ссылка отдельного задания вида task-10401/ или его ID, а не всего каталога.'
        )
    return BASE + f'task-{int(match[1])}/'


def asset_url(value):
    url = urljoin(BASE, str(value))
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        raise ImportProblem('Некорректный адрес вложения.') from None
    if parts.hostname == 'storage.yandexcloud.net' and not parts.path.startswith(
        '/freemium-app-storage/'
    ):
        raise ImportProblem('Неизвестное хранилище вложений. Добавьте файл вручную.')
    if (
        parts.scheme != 'https'
        or parts.hostname not in ALLOWED_HOSTS
        or port not in (None, 443)
        or parts.username
        or parts.password
    ):
        raise ImportProblem('Вложение ведёт на неподдерживаемый адрес. Добавьте его вручную.')
    return url


class PublicFetcher:
    """Ограниченные скачивания только с известных HTTPS-хостов, без cookies/скриптов."""

    def __init__(self):
        self.client = httpx.Client(
            timeout=httpx.Timeout(20, connect=10),
            follow_redirects=False,
            trust_env=False,
            headers={'User-Agent': 'EGE-Praktikum/1.0 (single-task teacher import)'},
        )
        self.started = time.monotonic()
        self.total = 0

    def close(self):
        self.client.close()

    def download(self, url, destination, limit=MAX_FILE):
        url = asset_url(url)
        try:
            for _ in range(4):
                with self.client.stream('GET', url) as response:
                    if response.is_redirect:
                        url = asset_url(urljoin(url, response.headers.get('location', '')))
                        continue
                    if response.status_code != 200:
                        raise ImportProblem(
                            f'Источник вернул HTTP {response.status_code}. Возможно, материал недоступен.'
                        )
                    size = 0
                    with destination.open('wb') as target:
                        for chunk in response.iter_bytes(65536):
                            size += len(chunk)
                            self.total += len(chunk)
                            if size > limit or self.total > MAX_TOTAL:
                                raise ImportProblem(
                                    'Превышен допустимый размер загрузки: 20 МБ на файл, 60 МБ суммарно.'
                                )
                            if time.monotonic() - self.started > 90:
                                raise ImportProblem(
                                    'Загрузка заняла слишком много времени. Повторите позже.'
                                )
                            target.write(chunk)
                    return size
            raise ImportProblem('Слишком много перенаправлений источника.')
        except httpx.HTTPError as error:
            raise ImportProblem(
                'Не удалось подключиться к источнику. Проверьте интернет на сервере и повторите попытку.'
            ) from error


class FlightParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.in_script = False
        self.chunks = []

    def handle_starttag(self, tag, attrs):
        self.in_script = tag == 'script' or self.in_script

    def handle_endtag(self, tag):
        if tag == 'script':
            self.in_script = False

    def handle_data(self, data):
        if self.in_script:
            self.chunks.append(data)


def extract_task(document, source_id):
    parser = FlightParser()
    parser.feed(document)
    flight = []
    decoder = json.JSONDecoder()
    for script in parser.chunks:
        for match in re.finditer(r'self\.__next_f\.push\(', script):
            try:
                record, _ = decoder.raw_decode(script[match.end() :])
            except ValueError:
                continue
            if (
                isinstance(record, list)
                and len(record) > 1
                and record[0] == 1
                and isinstance(record[1], str)
            ):
                flight.append(record[1])
    text = ''.join(flight)
    for match in re.finditer(r'"task"\s*:\s*', text):
        try:
            task, _ = decoder.raw_decode(text[match.end() :])
        except ValueError:
            continue
        if not isinstance(task, dict) or str(task.get('shortId')) != source_id:
            continue
        if task.get('examType') != 'ege' or task.get('subjectId') != 43:
            raise ImportProblem('Карточка не относится к ЕГЭ по информатике.')

        # React Flight may put long strings into UTF-8 length-prefixed records.
        def resolve(value):
            if isinstance(value, str) and value.startswith('$$'):
                return value[1:]
            if isinstance(value, str) and re.fullmatch(r'\$[0-9a-f]+', value):
                key = value[1:]
                ref = re.search(r'(?:^|\n)' + re.escape(key) + r':T([0-9a-f]+),', text)
                if not ref:
                    raise ImportProblem(
                        'Часть условия имеет неизвестный формат. Импорт отменён, чтобы не потерять текст.'
                    )
                raw = text[ref.end() :].encode('utf-8')[: int(ref[1], 16)]
                return raw.decode('utf-8')
            if isinstance(value, list):
                return [resolve(item) for item in value]
            if isinstance(value, dict):
                return {key: resolve(item) for key, item in value.items()}
            return value

        return resolve(
            {
                key: value
                for key, value in task.items()
                if key
                in {
                    'shortId',
                    'kimId',
                    'examType',
                    'subjectId',
                    'topicName',
                    'title',
                    'content',
                    'answerContent',
                    'matrixSpec',
                    'matrixAnswerValues',
                    'files',
                }
            }
        )
    raise ImportProblem(
        'Структура карточки не распознана. Сайт мог изменить формат или ограничить доступ. Задание не добавлено.'
    )


class ConditionWriter:
    def __init__(self):
        self.images = []
        self.warnings = []

    def warn(self, text):
        if text not in self.warnings:
            self.warnings.append(text)

    def render(self, node, plain=False, depth=0):
        if depth > 50 or not isinstance(node, dict):
            raise ImportProblem('Некорректная структура условия.')
        kind = node.get('type')
        attrs = node.get('attrs') or {}
        if not isinstance(attrs, dict):
            raise ImportProblem('Некорректные параметры элемента условия.')
        if kind == 'text':
            text = str(node.get('text', ''))
            if not plain:
                text = html.escape(text, quote=False)
                for mark in node.get('marks', []):
                    tag = {'superscript': 'sup', 'subscript': 'sub'}.get(mark.get('type'))
                    if tag:
                        text = f'<{tag}>{text}</{tag}>'
            return text
        if kind == 'formula':
            formula = attrs.get('latex')
            if not isinstance(formula, str) or not formula.strip():
                raise ImportProblem('Не распознана формула условия.')
            if plain:
                return formula
            if len(formula) > 10000:
                raise ImportProblem('Слишком длинная формула.')
            return (
                ('\\[' + formula + '\\]') if attrs.get('displayMode') else ('\\(' + formula + '\\)')
            )
        if kind == 'image':
            if not plain:
                if not isinstance(attrs.get('src'), str) or not attrs['src']:
                    raise ImportProblem('В условии не найдена ссылка изображения.')
                self.images.append({'url': attrs['src'], 'name': attrs.get('alt') or ''})
            return ''
        if kind == 'hardBreak':
            return '\n'
        children = ''.join(
            self.render(child, plain, depth + 1) for child in node.get('content', [])
        )
        if kind in (
            'doc',
            'paragraph',
            'heading',
            'codeBlock',
            'bulletList',
            'orderedList',
            'listItem',
            'blockquote',
        ):
            return children + (
                '\n\n'
                if kind in ('paragraph', 'heading', 'codeBlock')
                else '\n'
                if kind == 'listItem'
                else ''
            )
        tags = {'table': 'table', 'tableRow': 'tr', 'tableCell': 'td', 'tableHeader': 'th'}
        if kind in tags:
            if plain:
                return children + (
                    '\n'
                    if kind == 'tableRow'
                    else '\t'
                    if kind in ('tableCell', 'tableHeader')
                    else ''
                )
            tag = tags[kind]
            span = ''
            if tag in ('td', 'th'):
                children = children.strip()
                for attribute in ('colspan', 'rowspan'):
                    count = attrs.get(attribute, 1)
                    if type(count) is int and 1 < count <= 100:
                        span += f' {attribute}="{count}"'
            return f'<{tag}{span}>{children}</{tag}>'
        if kind == 'horizontalRule':
            return '\n────\n'
        # Never silently drop unknown content nodes (e.g. an embedded diagram).
        raise ImportProblem(
            f'В условии встретился неподдерживаемый элемент «{str(kind)[:80]}». Добавьте это задание вручную.'
        )


def draft_from_task(task, url):
    writer = ConditionWriter()
    pool = task.get('kimId')
    if type(pool) is not int or not 1 <= pool <= 27:
        raise ImportProblem('Не удалось определить номер задания от 1 до 27.')
    body = writer.render(task.get('content', {})).strip()
    if not body:
        raise ImportProblem('В карточке отсутствует условие.')
    expected = ''
    if isinstance(task.get('answerContent'), dict):
        try:
            expected = writer.render(task['answerContent'], plain=True).strip()
        except ImportProblem:
            writer.warn('Эталон имеет сложный формат: заполните его вручную.')
    if not expected:
        writer.warn(
            'Эталон не найден. Укажите его вручную или оставьте задание для ручной проверки.'
        )
    if pool in (19, 20, 21):
        writer.warn(
            'Связка 19–21 автоматически не создаётся. Импортируйте остальные задания той же игры и свяжите их вручную.'
        )
    if task.get('matrixSpec') not in (None, '$undefined'):
        writer.warn(
            'У источника указан табличный ответ. Настройте строки и столбцы ответа перед сохранением.'
        )
    assets = [
        {
            'url': item['url'],
            'image': True,
            'name': PurePosixPath(unquote(urlsplit(str(item['url'])).path)).name or 'image',
        }
        for item in writer.images
    ]
    files = task.get('files', [])
    if not isinstance(files, list):
        raise ImportProblem('Не распознан список файлов задания.')
    for item in files:
        if not isinstance(item, dict) or not item.get('url'):
            raise ImportProblem('Не распознана ссылка файла с данными.')
        assets.append(
            {
                'url': item['url'],
                'image': False,
                'name': item.get('name')
                or PurePosixPath(unquote(urlsplit(item['url']).path)).name
                or 'data',
            }
        )
    unique = {}
    for item in assets:
        item['url'] = asset_url(item['url'])
        unique.setdefault(item['url'], item)
    if len(unique) > MAX_ASSETS:
        raise ImportProblem(
            'В карточке слишком много вложений для одиночного импорта (максимум 12).'
        )
    if writer.images:
        writer.warn('Изображения сохраняются как вложения и отображаются под условием.')
    writer.warn('Проверьте формулы, таблицы и эталон в предпросмотре перед сохранением.')
    return {
        'source_url': url,
        'source_id': str(task['shortId']),
        'pool': pool,
        'title': (task.get('topicName') or task.get('title') or f'Задание {pool}')[:200],
        'body': body,
        'kind': 'text',
        'expected': expected,
        'answer_rows': 0,
        'answer_cols': 0,
        'assets': list(unique.values()),
        'warnings': writer.warnings,
    }

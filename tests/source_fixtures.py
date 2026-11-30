"""Собственное синтетическое условие: сетевые тесты не зависят от чужого банка."""

import base64
import json

from source_import import ImportProblem

PNG = base64.b64decode(
    'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII='
)
IMAGE = 'https://s3-bank.100points.ru/test/illustration.png'
FILE = 'https://s3-bank.100points.ru/test/data.csv'
TASK = {
    'shortId': '880001',
    'kimId': 3,
    'examType': 'ege',
    'subjectId': 43,
    'topicName': 'Синтетическая таблица для импорта',
    'content': {
        'type': 'doc',
        'content': [
            {
                'type': 'paragraph',
                'content': [
                    {'type': 'text', 'text': 'Найдите сумму из таблицы. '},
                    {'type': 'formula', 'attrs': {'latex': 'a_{0}+2^{10}', 'displayMode': False}},
                ],
            },
            {
                'type': 'table',
                'content': [
                    {
                        'type': 'tableRow',
                        'content': [
                            {
                                'type': 'tableHeader',
                                'content': [
                                    {
                                        'type': 'paragraph',
                                        'content': [{'type': 'text', 'text': 'Число'}],
                                    }
                                ],
                            }
                        ],
                    },
                    {
                        'type': 'tableRow',
                        'content': [
                            {
                                'type': 'tableCell',
                                'attrs': {'colspan': 2},
                                'content': [
                                    {
                                        'type': 'paragraph',
                                        'content': [{'type': 'text', 'text': '42'}],
                                    }
                                ],
                            }
                        ],
                    },
                ],
            },
            {'type': 'image', 'attrs': {'src': IMAGE}},
        ],
    },
    'answerContent': {
        'type': 'doc',
        'content': [{'type': 'paragraph', 'content': [{'type': 'text', 'text': '42'}]}],
    },
    'files': [{'name': 'данные.csv', 'url': FILE}],
}


def task_html(task=None):
    record = '1:' + json.dumps(['component', {'task': task or TASK}], ensure_ascii=False) + '\n'
    return (
        '<html><script>self.__next_f.push('
        + json.dumps([1, record], ensure_ascii=False)
        + ')</script></html>'
    )


class FixtureFetcher:
    def close(self):
        pass

    def download(self, url, destination, limit=0):
        if url.endswith('/task-880001/'):
            data = task_html().encode('utf-8')
        elif url == IMAGE:
            data = PNG
        elif url == FILE:
            data = b'value\n42\n'
        else:
            raise ImportProblem('Синтетический источник недоступен')
        destination.write_bytes(data)
        return len(data)

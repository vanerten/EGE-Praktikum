from io import BytesIO
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from test_scoring import setup


def sheet(content, index=1):
    with ZipFile(BytesIO(content)) as book:
        assert book.testzip() is None
        return ET.fromstring(book.read(f'xl/worksheets/sheet{index}.xml'))


def test_excel_access(tmp_path, monkeypatch):
    _, teacher, student, _ = setup(tmp_path, monkeypatch)
    url = '/api/admin/analytics/export?kind=xlsx'
    assert student.get(url).status_code == 403
    response = teacher.get(url + '&day=2000-01-01')
    assert response.status_code == 200
    assert '.xlsx' in response.headers['content-disposition']
    assert len(sheet(response.content).findall('.//{*}row')) == 1


def test_excel_pairs():
    from analytics import answers_xlsx

    def attempt(number, expected):
        return dict(
            name='Тест Имя',
            exam_id=number,
            variant_title='Фиксированный' if number == 1 else '',
            closed=True,
            scoring=dict(primary=1, test=None, pending=1, maximum=4),
            answer_cells={
                13: dict(expected=expected, answer='=2+2', status='incorrect', score=0),
                40: dict(expected='', answer='', status='pending', score=None),
                27: dict(expected='А & Б', answer='001\n002', status='partial', score=1),
            },
        )

    root = sheet(answers_xlsx({'rows': [attempt(1, '007'), attempt(2, '008')]}))
    rows = [[c.findtext('{*}is/{*}t') for c in r] for r in root.findall('.//{*}row')]
    assert rows[0] == [
        'Вариант',
        'Ученик / работа',
        'Строка',
        '13',
        '13.2',
        '27',
        'Первичный балл',
        'Тестовый балл',
    ]
    assert rows[1][0] == 'Фиксированный'
    assert rows[1][2:6] == ['Эталон', '007', 'Нет эталона', 'А & Б']
    assert rows[2][1:4] == ['=2+2', 'Нет ответа', '001\n002']
    assert rows[2][-1] == 'На проверке'
    assert rows[3][3] == '008'
    assert {m.get('ref') for m in root.findall('.//{*}mergeCell')} == {
        'A2:A3',
        'B2:B3',
        'A4:A5',
        'B4:B5',
    }
    assert root.find('.//{*}f') is None


def test_xlsx_uses_saved_scale_and_grades(tmp_path, monkeypatch):
    _, teacher, student, h = setup(tmp_path, monkeypatch)
    cfg = teacher.get('/api/admin').json()['scoring']
    cfg['scale'][3] = 22
    teacher.post('/api/admin/scoring', json=cfg, headers=h).raise_for_status()
    eid = student.post('/api/start', json={}, headers=h).json()['exam_id']
    cfg['scale'][3] = 20
    teacher.post('/api/admin/scoring', json=cfg, headers=h).raise_for_status()
    url = '/api/admin/analytics/export?kind=xlsx'

    def value(root, address):
        cell = root.find(f".//{{*}}c[@r='{address}']")
        return cell.findtext('{*}v') or cell.findtext('{*}is/{*}t')

    active = sheet(teacher.get(url + '&include_running=true').content)
    assert value(active, 'AF3') == 'В работе'
    student.post('/api/finish', json={}, headers=h).raise_for_status()
    for pool in (1, 26, 27):
        teacher.post(
            f'/api/admin/results/{eid}/{pool}', json={'score': 1}, headers=h
        ).raise_for_status()
    export = teacher.get(url).content
    main = sheet(export)
    assert value(main, 'A2') == str(eid)
    assert value(main, 'AE3') == '3'
    assert value(main, 'AF3') == '22'
    assert value(sheet(export, 2), 'AC2') == '1'
    with ZipFile(BytesIO(export)) as book:
        styles = ET.fromstring(book.read('xl/styles.xml'))

        def color(address):
            style = main.find(f".//{{*}}c[@r='{address}']").get('s')
            fill = styles.find('{*}cellXfs')[int(style)].get('fillId')
            return styles.find('{*}fills')[int(fill)].find('.//{*}fgColor').get('rgb')

        assert color('D3') == 'FFC6EFCE'
        assert color('E3') == 'FFFFC7CE'
        assert color('AC3') == 'FFFFEB9C'

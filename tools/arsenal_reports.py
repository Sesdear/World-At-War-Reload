"""Render reviewable arsenal reports from the immutable baseline and evidence."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re

from arsenal_audit import DOCS, ROOT


def read(name):
    return json.loads((DOCS / name).read_text())


def table(headers, rows):
    def cell(value):
        return str(value).replace('|', '/').replace('\n', '<br>')
    return '\n'.join(['| ' + ' | '.join(headers) + ' |',
                      '| ' + ' | '.join('---' for _ in headers) + ' |']
                     + ['| ' + ' | '.join(map(cell, row)) + ' |' for row in rows]) + '\n'


def link(path, label=None):
    # Repository-relative Markdown destinations support spaces through <...>.
    return f'[{label or path}](<../../{path}>)'


def write(name, text):
    (DOCS / name).write_text(text.rstrip() + '\n')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--engine-dir', required=True, type=Path)
    args = parser.parse_args()
    baseline, manifest, textures = read('baseline-summary.json'), read('expansion-manifest.json'), read('texture-manifest.json')
    old = {n['hq']: n for n in baseline['nations']}
    after = {n['hq']: n for n in read('after-summary.json')}
    nations, units = manifest['nations'], manifest['units']
    log = (args.engine_dir / 'probe.log').read_text(errors='replace')
    complete = re.search(r'ARSENAL COMPLETE variants=(\d+) buttons=(\d+) queueCompletions=(\d+) nations=23 nuclearShots=1656', log)
    assert complete and int(complete[1]) == len(units), 'Final engine evidence must match the generated arsenal'
    hits = {m[0]: int(m[1]) for m in re.findall(r'NATIONAL PASS (\w+) tiers=3 realNuclearShots=72 hits=(\d+)', log)}
    assert len(hits) == 23 and 'VN' not in hits
    cases = {r[0]: r[1:] for r in (line.split('\t') for line in (DOCS / 'engine-defenses.tsv').read_text().splitlines())}
    evidence = {'engine': 'Rusted Warfare 1.15 build 28', 'isolated_directory': str(args.engine_dir),
                'source_commit': baseline['commit'], 'single_mod': 'World At War Reload; built-in MegaBuilders disabled',
                'command': "bash tests/manual/run-arsenal.sh '/media/sec_ssd/StemLibary/steamapps/common/Rusted Warfare'",
                'variants': int(complete[1]), 'production_buttons': int(complete[2]), 'completed_queues': int(complete[3]),
                'national_interception_cases': hits, 'nuclear_shots': 1656,
                'radars_constructed': re.findall(r'CHECK radar_built_(\w+)=true', log),
                'log_sha256': hashlib.sha256((args.engine_dir / 'probe.log').read_bytes()).hexdigest(),
                'manifest_sha256': hashlib.sha256((DOCS / 'expansion-manifest.json').read_bytes()).hexdigest()}
    assert len(evidence['radars_constructed']) == 23
    write('engine-evidence.json', json.dumps(evidence, ensure_ascii=False, indent=2))
    write('engine-acceptance.log', '\n'.join(line for line in log.splitlines() if line.startswith(('CHECK ', 'NATIONAL PASS ', 'ARSENAL COMPLETE '))))
    all_new = len(units)
    roots = sum(bool(u['production']) for u in units)
    painted = sum(bool(t['file']) for t in textures['files'])
    count = Counter(u['nation'] for u in units)
    root_count = Counter(u['nation'] for u in units if u['production'])
    texture_count = Counter(t['nation'] for t in textures['files'] if t['file'])
    family = {'US': 'НАТО / США', 'RU': 'Россия', 'CH': 'Китай', 'IS': 'Израиль', 'IRN': 'Иран', 'DPRK': 'КНДР'}
    defense_donor = lambda n: n['code'] if n['code'] in family else n['donor']
    note = ('Число юнитов — доступные через дерево производства конфигурации юнитов, не являющихся зданиями, включая '
            'альтернативные состояния, общий арсенал ООН/наёмников и подфракции. Это не число уникальных моделей. '
            'ПРО и РЛС учтены отдельно, включая развёрнутые здания. Фактическое появление кнопок проверено движком; '
            'не все динамические ограничения сценария моделируются статическим обходом.\n\n')
    rows = []
    for n in nations:
        b, a, code = old[n['hq']], after[n['hq']], n['code']
        rows.append([n['name_ru'] + f' ({code})', n['block'], n['donor'], len(b['units']), len(a['units']),
                     f'{root_count[code]} / {count[code]}', texture_count[code],
                     ', '.join(f'{p}: {len(m)}' for p, m in a['factory'].items()),
                     ', '.join(f'{p}: {len(m)}' for p, m in a['modern_factory'].items())])
    summary = table(['Нация', 'Игровой блок', 'Основной донор', 'До', 'После', 'Новые производимые / все состояния', 'Текстуры', 'Factory после', 'Modern Factory после'], rows)
    write('FACTION_BLOCKS.md', '# Игровые блоки и фактические фракции\n\n'
          'Основание — действующие `choser/chooser.ini`, `choser/chooser vs.ini` и достижимость от национального HQ. '
          'Все 24 исходные нации сохранены. Коды CH и CN означают Китай и Канаду соответственно. '
          'Классификация служит выбору доноров и не меняет игровые политические теги.\n\n' + note + summary + '\n'
          'НАТО использует США, дополнительно Великобританию, Испанию, Францию, Германию, Южную Корею и Бразилию. '
          'Япония включена в игровой блок НАТО. Китай, Израиль, Иран и КНДР сохраняют собственную линейку ПРО; '
          'для Индии выбрана российская линейка. Венесуэла расширена обычной техникой российского арсенала без новой ПРО/РЛС.\n\n'
          'Дополнительно: USMC — 6 производимых / 7 конфигураций, RUVDV — 4 / 4. '
          'Dormant EUAF Factory получает 6 / 7, но самостоятельная нация EUAF не включается в chooser. '
          'Доступность старых HQ и производственных зданий не расширялась.\n')

    empty, factory_rows = [], []
    seen = set()
    for n in nations:
        b, a = old[n['hq']], after[n['hq']]
        for key in ('factory', 'modern_factory'):
            for p, menu in b[key].items():
                if p in seen:
                    continue
                seen.add(p)
                added = sorted(set(a[key][p]) - set(menu))
                factory_rows.append([n['name_ru'], p, 'Factory' if key == 'factory' else 'Modern Factory', len(menu), len(a[key][p]), ', '.join(added) or '—'])
                if key == 'factory' and not menu:
                    empty.append(p)
    euaf = [u['id'] for u in units if u['nation'] == 'EUAF' and u['production']]
    factory_rows.append(['EUAF (неактивная подфракция)', 'euaf_factory', 'Factory', 0, len(euaf), ', '.join(euaf)])
    empty.append('euaf_factory')
    write('FACTORY_COVERAGE.md', '# Покрытие производственных меню\n\n'
          'Все 27 существующих обычных Factory, включая подфракции, теперь имеют ассортимент. '
          'Ранее пустые 10: `' + '`, `'.join(empty) + '`. Полные списки до/после — в JSON снимках.\n\n'
          'У США и российского донора сохранено фактическое размещение исходных машин. '
          'Новая классификация по историческим годам не применялась: обычная Factory США содержит M1134 и M10 Booker, '
          'российская — BTR-90, BMPT, Khrizantema и T-14. НАТО получает также существующие Ares, M113 TOA, M48A3K и M60 BR. '
          'Уже доступные модели повторно не добавляются.\n\n' + table(['Нация', 'Здание', 'Тип', 'До', 'После', 'Добавленные кнопки'], factory_rows) + '\n'
          'Для 41 нового пункта в 8 Modern Factory и 15 Docks дописаны отдельные секции `canBuild_arsenal_*`. '
          'Это требуется из-за исходного techLevel 2 юнита при techLevel 1 здания: один `builtFrom` не отображал кнопку. '
          'Исходные уровни, цены и списки не менялись; точные дописанные байты записаны в `production-additions.json`. '
          'Общие аэродромы БПЛА ограничивают новые национальные кнопки наличием своего HQ; проверены включение и блокировка чужой нации. '
          '`generic_strategic_airstrip` — склад с `disableUse`, поэтому новые самолёты в него не добавлялись.\n\n'
          f'Движок подтвердил {evidence["production_buttons"]} кнопок и завершил производство всех 134 добавлений обычных Factory, '
          'а также 69 национальных систем ПРО. Кнопки прочих заводов разрешены загрузчиком; '
          'полный цикл производства каждой отдельной авиационной/морской конфигурации не прогонялся.\n')

    nuclear_rows = []
    for n in nations:
        code, hq = n['code'], n['hq']
        b, a = old[hq], after[hq]
        added = sorted(set(a['bmd']) - set(b['bmd']))
        case = cases.get(code)
        nuclear_rows.append([n['name_ru'], n['block'], family.get(defense_donor(n), defense_donor(n)),
                             'да' if b['bmd'] else 'нет', ', '.join(added) or '—', ', '.join(a['radar']) or '—',
                             (case[1] + '; РЛС: ' + case[3]) if case else '—',
                             '1, 2, 3' if case else 'исключение',
                             f'PASS: 72 настоящих ядерных ракет, {hits[code]} перехватов; РЛС построена' if case else 'Не добавлена; до/после 0'])
    write('NUCLEAR_DEFENSE_COVERAGE.md', '# Покрытие противоядерной защитой\n\n'
          'Все 23 обязательные нации имеют доступ к трём существующим эшелонам ПРО и совместимой РЛС. '
          'Единственное исключение — Венесуэла; у неё до и после изменений нет ПРО/РЛС.\n\n'
          'До расширения без ПРО: Сирия, Австралия, Япония, Филиппины, Аргентина, Индия, Южная Корея, Бразилия '
          'и Венесуэла. Первые восемь получили системы; Украина дополнительно получила РЛС для своей существующей российской ПРО.\n\n'
          + table(['Нация', 'Игровой блок', 'Донор ПРО', 'ПРО до', 'Добавленные состояния ПРО', 'РЛС', 'Производство / строитель РЛС', 'Эшелоны', 'Проверка в движке'], nuclear_rows) + '\n'
          'Проверены native production queue, реальное строительство РЛС инженером, Deploy, Undeploy, сохранение HP/боезапаса, '
          'Dispose и поддержка РЛС на каждом из трёх эшелонов. 1656 боеприпасов созданы исходными `nukeLauncherWest` и '
          '`nukeLauncherEast`; движок выбирает цель, расходует перехватчик, применяет свой RNG и удаляет ракету при попадании. '
          'Положение ракет задаётся в зоне ПРО для отделения перехвата от времени полёта. Инженер удерживается внутри исходной nanoRange; глобальный поиск пути и объезд препятствий этим тестом не проверяются. Это контролируемый тест движка, не полная партия.\n\n'
          + table(['Параметр', 'Tier 1', 'Tier 2', 'Tier 3'], [
              ['Цена', 165000, 330000, 550000], ['HP', 1200, 1800, 2500], ['Боезапас', 4, 6, 8],
              ['Восстановление', '15s', '12s', '10s'], ['Дальность без / с РЛС', '200 / 600', '200 / 600', '200 / 600'],
              ['Шанс без / с РЛС', '30% / 50%', '40% / 70%', '50% / 70%']]) + '\n'
          'Значения текущего master совпали с заданием: 20 игровых единиц на клетку. РЛС: цена 30000, HP 2500, '
          'footprint 3×3, мощность 350, радиус 600 (30 клеток). Все значения наследуются без правок. '
          'Российский комплект сохраняет исходное улучшение А-135 → А-235. Старый обычный Patriot НАТО также '
          'сохраняет переход в PAC-3: дополнительные национальные состояния не являются дублирующими кнопками производства. '
          'Израильская, китайская, иранская и северокорейская основные линейки сохранены.\n')

    added_text = f'# Добавленные национальные варианты\n\nВсего {roots} производимых вариантов / {all_new} конфигураций с альтернативными состояниями.\n\n' + note
    for n in nations + [{'code': 'USMC', 'name_ru': 'Морская пехота США'}, {'code': 'RUVDV', 'name_ru': 'ВДВ России'}, {'code': 'EUAF', 'name_ru': 'EUAF (неактивная подфракция)'}]:
        code = n['code']
        added_text += f'## {n["name_ru"]} ({code})\n\n'
        rows = []
        for u in units:
            if u['nation'] != code:
                continue
            p = u['production']
            restricted = bool(u.get('availability'))
            rows.append([link(u['file'], u['id']), link(u['source_file'], u['source']),
                         ', '.join(p['producers']) if p else 'недоступен для производства' if restricted else 'состояние / зависимость',
                         p['reason'] if p else 'Искандер разрешён только России; ID сохранён для сохранений' if restricted else 'национальный переход исходного юнита'])
        added_text += table(['Новый вариант', 'Исходный юнит', 'Производство', 'Назначение'], rows) + '\n'
    write('ADDED_UNITS.md', added_text)

    texture_text = ('# Адаптация текстур\n\n'
                    f'{painted} отдельных PNG адаптированы; {len(textures["files"])-painted} нейтральных компонентов оставлены по исходным ссылкам. '
                    'Новые модели и текстуры боеприпасов не создавались.\n\n'
                    'Перед адаптацией анализировались по пять исходных национальных спрайтов; примеры — '
                    '[national-style-reference.png](national-style-reference.png), пары исходник/копия — [texture-comparison.png](texture-comparison.png). Маска выделяет окрашенные поверхности, '
                    'защищает TeamColor, малую alpha, тёмные колёса/гусеницы/тени, нейтральный металл, яркие обозначения и насыщенное стекло. '
                    'Палитра берётся из тёмного/среднего/светлого диапазонов получателя; исходная яркость сохраняет детали и рисунок. '
                    'Это перекраска окрашенных поверхностей, одобренная пользователем; размер, геометрия, точки крепления и слои не меняются. '
                    'Спрайты корпуса, башни, пусковой установки, антенн, wreck и обоих состояний обрабатываются раздельно.\n\n'
                    'Пиксельный тест независимо проверяет размеры/alpha, разрешённость каждого изменённого пикселя, '
                    'сохранность остальных пикселей и SHA-256 исходника. Список ниже включает все обработанные компоненты, '
                    'в том числе сохранённые без изменений. Маски и полные хеши — в `texture-manifest.json`.\n\n')
    for code in textures['samples']:
        texture_text += f'## {code}\n\nОбразцы палитры: ' + ', '.join(link(p) for p in textures['samples'][code]) + '.\n\n'
        rows = [[link(r['source']), link(r['file']) if r['file'] else 'исходная ссылка', f'{r["width"]}×{r["height"]}', r['changed_pixels'], link(r['mask'], 'маска') if r['mask'] else '—'] for r in textures['files'] if r['nation'] == code]
        texture_text += table(['Исходный компонент', 'Национальная копия', 'Размер', 'Изменено пикселей', 'Маска'], rows) + '\n'
    write('TEXTURE_ADAPTATION.md', texture_text)

    regression = read('regression.json')
    assert not any(regression[k] for k in ('removed_files', 'changed_original_game_files', 'removed_units', 'changed_old_effective_configs', 'removed_build_options'))
    checks = [['Удалено существующих юнитов', 0], ['Удалено существующих файлов', 0], ['Удалено производственных возможностей', 0],
              ['Изменено цен существующих юнитов', 0], ['Изменено характеристик существующих юнитов', 0], ['Изменено оригинальных текстур', 0],
              ['Создано новых моделей', 0], ['Создано новых типов боеприпасов', 0]]
    write('REGRESSION_RESULTS.md', '# Регрессионные проверки\n\n' + table(['Обязательный показатель', 'Результат'], checks) + '\n'
          f'База `{baseline["commit"]}`: {baseline["files"]} файлов, {baseline["units"]} ID. '
          '`OldUnits ⊆ NewUnits`, `OldBuildOptions ⊆ NewBuildOptions`, равенство эффективных старых конфигураций '
          'с учётом наследования/статических макросов и SHA-256 старых текстур подтверждены `arsenal_audit.py verify` '
          'и независимыми тестами. Старые игровые файлы побайтно совпадают после снятия только точных зарегистрированных '
          'дописанных секций `canBuild_arsenal_*`; исходный префикс также проверяется по SHA-256. '
          'Дописанные 41 кнопка не исключают старые характеристики из проверки.\n\n'
          'Клоны проверяются по отдельному списку разрешённых изменений: идентификация, принадлежность, производство, '
          'ресурсы графики/звука и национальные ссылки. Боевые поля, оружие, projectile и AI наследуются; '
          'движок дополнительно сравнил все публичные runtime stats каждого из 1615 вариантов с донором. '
          'Проверена недоступность чужих национальных вариантов через общий аэродром и достижимость своих.\n\n'
          'Полный unittest: 126 тестов; 125 PASS, 1 исходный FAIL `test_assets_and_author_history_unchanged` '
          'из-за старого SHA-256 `changelog.txt`. То же падение воспроизводилось на исходном master (119/120 PASS). '
          'Исходник и исторический ожидаемый хеш не подгонялись. Свежий лог: `unittest.log`.\n\n'
          f'Изолированный RW 1.15: {evidence["variants"]} конфигураций, {evidence["production_buttons"]} кнопок, '
          f'{evidence["completed_queues"]} завершённых очередей, 23 построенные РЛС, '
          '23 нации × 3 эшелона × 2 исходных ядерных снаряда × 12 запусков = 1656. '
          'Каждый эшелон каждой нации перехватил оба исходных типа. Журнал — '
          '[engine-acceptance.log](engine-acceptance.log), метаданные/контрольные суммы — [engine-evidence.json](engine-evidence.json).\n\n'
          'В тестовом профиле была активна одна текущая копия World At War Reload; остальные моды и пользовательские '
          'настройки не изменялись. Существующий движок использовался без правок. Это контролируемый запуск с `-nodisplay`, '
          'а не полноценная визуальная партия. Не подтверждены: сетевой мультиплеер/синхронизация, '
          'полная AI-партия с самостоятельным развитием от HQ, визуальная анимация каждого компонента в игре, '
          'все производственные очереди авиации/флота и длинные игровые сценарии снабжения/ремонта. '
          'Существующие правила AI и эти механики не изменялись.\n\n'
          'Воспроизведение:\n\n```bash\npython3 tools/arsenal_audit.py verify\npython3 -m unittest discover -s tests\n'
          'bash tests/manual/run-arsenal.sh "/path/to/Rusted Warfare"\n```\n')

    categories = []
    for n in nations:
        b, a = old[n['hq']], after[n['hq']]
        categories.append([n['name_ru'], *(f'{len(b[k])} → {len(a[k])}' for k in ('spaa', 'spa', 'mlrs')), 'да' if a['bmd'] else 'нет (исключение)', ', '.join(a['radar']) or '—'])
    write('REPORT.md', '# National Arsenal Expansion — итоговый отчёт\n\n'
          f'Ветка `hlnikniky/balance` пересоздана от master `{baseline["commit"]}` по указанию пользователя. '
          f'Добавлены {roots} производимых национальных вариантов и их состояния: всего {all_new} конфигураций, '
          f'{painted} адаптированные копии PNG. Все 24 исходные нации доступны в chooser. '
          'Заполнены все 10 ранее пустых Factory; существующий контент сохранён.\n\n'
          'По последующей правке пользователя «Искандер» доступен только РФ. У Китая, Ирана, Венесуэлы, '
          'Сирии, Украины, Индии и КНДР отключены семь национальных кнопок производства; '
          '14 конфигураций с состояниями сохранены для существующих сохранений. '
          'Российская машина, её цена и характеристики не изменены. Ограничение закреплено в генераторе, '
          'статическом тесте всех деревьев и проверке меню движком для всех 24 наций.\n\n'
          'У 23 наций есть три эшелона ПРО и РЛС; Венесуэла — единственное исключение. '
          'Изолированный запуск настоящего движка подтвердил производство ПРО, строительство РЛС, '
          'развёртывание/сворачивание, Dispose и перехваты при 1656 запусках реальных игровых ядерных ракет. '
          'Полная приёмка по AI, мультиплееру и визуальному отображению всех компонентов остаётся открытой; '
          'границы проверки перечислены в [REGRESSION_RESULTS.md](REGRESSION_RESULTS.md).\n\n'
          + note + summary + '\n' + table(['Нация', 'ПВО до → после', 'САУ до → после', 'РСЗО до → после', 'ПРО', 'РЛС'], categories) + '\n'
          'ПВО/САУ/РСЗО в таблице — категории исходных каталогов с учётом происхождения клона и состояний. '
          'Дополнены также танки, БМП/БТР, лёгкая техника, авиация, вертолёты, БПЛА и корабли в уже существующих подходящих зданиях. '
          'Инженеры и логистика сохранили свои исходные линии; новые заводы и алгоритмы не создавались.\n\n'
          'Документы: [блоки и доноры](FACTION_BLOCKS.md), [Factory](FACTORY_COVERAGE.md), '
          '[ПРО](NUCLEAR_DEFENSE_COVERAGE.md), [все добавленные юниты](ADDED_UNITS.md), '
          '[все текстуры и маски](TEXTURE_ADAPTATION.md), [регрессии](REGRESSION_RESULTS.md). '
          'Машинные источники: `baseline.json.gz`, `expansion-manifest.json`, `texture-manifest.json`, '
          '`after-summary.json`, `production-additions.json`, `regression.json`.\n\n'
          'Ограничения: полная исходная техника не переклассифицировалась по годам; '
          'неактивная EUAF Factory заполнена без активации новой нации; старый общий стратегический склад '
          'не используется для новых самолётов. Спрайты без разрешённых окрашенных пикселей сохраняют исходную ссылку. '
          'Оригинальная российская, китайская, израильская, иранская и северокорейская ПРО сохранена. '
          'Изменения предназначены для ветки `hlnikniky/balance`; merge в master не выполнялся.\n')
    write('PROGRESS.md', '# Расширение арсеналов — ход работы\n\n'
          f'База: `{baseline["commit"]}`; ветка `hlnikniky/balance`, пересоздана от master. '
          'ADD-ONLY; единственное исключение из обязательной ПРО — Венесуэла.\n\n'
          'Этапы 1–14 завершены: 24 нации, исходный снимок, блоки, 10 пустых Factory, '
          'недостающие ПРО/РЛС, расширение категорий, маски камуфляжа, деревья производства, зависимости и регрессии.\n\n'
          'Этап 15 выполнен в изолированном контролируемом движке: 1615 вариантов, 986 кнопок, '
          '134 очереди обычных Factory, 69 очередей ПРО, 23 построенные РЛС и 1656 настоящих ядерных ракет. '
          'Визуальная полная партия, самостоятельная AI-партия и мультиплеер ещё не проверены.\n\n'
          'Этап 16 завершён: отчёт и полные каталоги сформированы. Точка продолжения — открытые игровые '
          'сценарии из `REGRESSION_RESULTS.md`, без повторной генерации арсенала.\n\n'
          'Последующая правка: «Искандеры» производятся только РФ; отключены семь национальных '
          'вариантов без удаления файлов и состояний. Генератор и проверки учитывают ограничение.\n\n'
          'Проверки сохранности PASS. Полный unittest: 125/126 PASS; единственный исходный FAIL — '
          'историческая контрольная сумма `changelog.txt`, присутствовавший на master. '
          'Публикация выполняется в ветку `hlnikniky/balance` по запросу пользователя.\n')
    print(f'Reports written: {len(nations)} nations, {roots} production roots, {all_new} configs, {painted} PNGs')


if __name__ == '__main__':
    main()

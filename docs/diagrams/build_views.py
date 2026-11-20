from pathlib import Path
from html import escape
import json
base=Path(__file__).resolve().parent
old=base/'cp2-system.html'
assert (base/'cp2-system-full.html').is_file(), 'Original full viewer is missing'
colors={'blue':('#eaf3ff','#87afe8','#205896'),'purple':('#f0edff','#b5a4e2','#614a9b'),'green':('#e7f6ef','#87c5ab','#266b50'),'amber':('#fff3df','#dfbb77','#855c1c'),'slate':('#f0f4f8','#acbbcc','#415570')}
class Drawing:
 def __init__(self,title,subtitle):
  self.bits=[f'<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="690" viewBox="0 0 1200 690" role="img" aria-label="{escape(title)}"><defs><marker id="arrow" markerWidth="9" markerHeight="9" refX="8" refY="4.5" orient="auto-start-reverse"><path d="M0 0L9 4.5L0 9" fill="#647a92"/></marker></defs><rect width="1200" height="690" rx="20" fill="#fff"/><g font-family="Arial, sans-serif">']
  self.text(30,40,title,26,'#152b44',700);self.text(30,70,subtitle,17,'#52687d')
 def text(self,x,y,t,size=18,color='#233c53',weight=400):self.bits.append(f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{weight}" fill="{color}">{escape(t)}</text>')
 def region(self,x,y,w,h,title,tone='slate'):
  fill,stroke,c=colors[tone];self.bits.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="16" fill="{fill}" fill-opacity=".38" stroke="{stroke}" stroke-dasharray="6 5"/>');self.text(x+18,y+30,title,15,c,700)
 def card(self,x,y,w,title,lines,kicker='',tone='blue',h=112):
  fill,stroke,c=colors[tone];self.bits.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="13" fill="{fill}" stroke="{stroke}" stroke-width="1.5"/>')
  if kicker:self.text(x+16,y+23,kicker,12,c,700)
  self.text(x+16,y+49,title,min(22,int((w-32)/max(1,len(title)*.58))),'#152b44',700)
  for i,line in enumerate(lines):self.text(x+16,y+76+i*23,line,17,'#41566a')
 def arrow(self,points,label='',both=False,dashed=False,lx=None,ly=None):
  self.bits.append(f'<path d="{points}" fill="none" stroke="#647a92" stroke-width="2.2" marker-end="url(#arrow)"'+(' marker-start="url(#arrow)"' if both else '')+(' stroke-dasharray="6 5"' if dashed else '')+'/>')
  if label:self.text(lx,ly,label,15,'#52687d',600)
 def note(self,x,y,lines):
  for i,line in enumerate(lines):self.text(x,y+i*25,line,18,'#41566a')
 def save(self,name):
  svg='\n'.join(self.bits+['</g></svg>']);(base/name).write_text(svg+'\n');return svg

views=[]
d=Drawing('Система целиком','Два отдельных пути: управление агентом сверху, доступ к файлам снизу.')
d.region(18,100,235,500,'КЛИЕНТ · FEDORA','blue');d.region(323,100,590,500,'СЕРВЕР · UBUNTU VM','purple');d.region(970,100,212,500,'ВНЕШНИЙ СЕРВИС','amber')
d.card(38,180,195,'GUI / CLI',['Запросы и события','HTTP + SSE'],'ПОЛЬЗОВАТЕЛЬ')
d.card(343,180,160,'Gateway',['Токен','Владелец сессии'],'ВХОД В СИСТЕМУ',h=112)
d.card(538,180,165,'Harness',['Цикл агента','История и лимиты'],'УПРАВЛЕНИЕ',tone='purple')
d.card(738,180,155,'LLM-прокси',['Ключ модели','Учёт токенов'],'ВЫЗОВ МОДЕЛИ',tone='amber')
d.card(990,180,172,'Провайдер',['Внешняя LLM','Ответ / tool calls'],'HTTPS API',tone='amber')
d.arrow('M233 236 H343','SSH-туннель',lx=244,ly=220);d.arrow('M503 236 H538');d.arrow('M703 236 H738');d.arrow('M893 236 H990','HTTPS',lx=915,ly=220)
d.card(508,340,220,'Sandbox manager',['Запускает инструмент','Создаёт контейнер'],'ИСПОЛНЕНИЕ',tone='purple');d.arrow('M620 292 V340','tool call',lx=634,ly=324)
d.card(508,478,220,'Sandbox · /work',['Новый на операцию','Без сети, non-root'],'DOCKER',tone='green',h=112);d.arrow('M618 452 V478')
d.card(38,478,195,'Папка клиента',['Исходники и правки'],'ФАЙЛЫ',tone='green',h=100);d.arrow('M233 528 H508','WebDAV → SSH → FUSE',both=True,lx=257,ly=511)
d.note(752,366,['Сбои и очистка:','watchdog +','mount guard.','См. вкладку 04.'])
d.note(32,628,['Стрелка GUI → Gateway показывает HTTP/SSE внутри SSH. Прямого подключения в обход туннеля нет.','Gateway и LLM-прокси — разные сервисы. Клиент не обращается к провайдеру модели напрямую.'])
views.append(('Обзор','Объясни сначала роли компонентов и два пути данных.',d.save('cp2-overview.svg')))

d=Drawing('Путь одного сообщения','Модель выбирает действие. Harness проверяет его и управляет исполнением.')
d.region(18,103,214,470,'КЛИЕНТ','blue');d.region(248,103,704,470,'СЕРВЕР · UBUNTU VM','purple');d.region(968,103,214,470,'ПРОВАЙДЕР','amber')
for x,title,lines,kicker,tone in [(32,'GUI / CLI',['Сообщение','и поток событий'],'1 · ПОЛЬЗОВАТЕЛЬ','blue'),(262,'Gateway',['Авторизация','и session owner'],'2 · ДОСТУП','blue'),(492,'Harness',['История модели','Лимиты и остановка'],'3 · АГЕНТНЫЙ ЦИКЛ','purple'),(722,'LLM-прокси',['messages + tools','Ответ и usage'],'4 · АДАПТЕР','amber'),(982,'LLM',['Текст или','tool calls'],'5 · МОДЕЛЬ','amber')]:d.card(x,180,186,title,lines,kicker,tone)
d.arrow('M218 236 H262','SSH',lx=223,ly=220);d.arrow('M448 236 H492');d.arrow('M678 236 H722',both=True);d.arrow('M908 236 H982','HTTPS',both=True,lx=917,ly=220)
d.card(492,394,210,'Sandbox manager',['Проверка аргументов','Контроль операции'],'6 · TOOL CALL',tone='purple')
d.card(732,394,205,'Sandbox',['Команда или файл','stdout / stderr / exit'],'7 · ИНСТРУМЕНТ',tone='green');d.arrow('M585 292 V394','start + events',lx=600,ly=350);d.arrow('M702 450 H732',both=True)
d.arrow('M597 506 V552 H470 V250 H492','Результат через manager → контекст',dashed=True,lx=493,ly=543)
d.note(34,610,['Повторяем цикл, пока модель вызывает инструменты. Ответ без tool calls завершает запуск.','Отмена, таймаут, критическая ошибка или лимит шагов останавливают цикл.','Клиент получает прогресс и один финальный result. Success ещё не означает правильный ответ БАФ.'])
views.append(('Запрос и модель','Пройди один цикл: запрос → модель → инструмент → новый контекст.',d.save('cp2-request.svg')))

d=Drawing('Как папка Fedora попадает в /work','Файлы остаются на клиенте. Ubuntu получает настоящее монтирование, а не синхронизированную копию.')
d.region(18,105,445,470,'КЛИЕНТ · FEDORA','blue');d.region(515,105,667,470,'СЕРВЕР · UBUNTU VM','purple')
d.card(36,205,184,'Папка',['Файлы пользователя','Правки редактора'],'НА ДИСКЕ КЛИЕНТА',tone='green')
d.card(262,205,183,'WebDAV',['WorkspaceServer','Только loopback'],'ЭКСПОРТЕР',tone='blue')
d.card(535,205,248,'rclone + FUSE',['В WORKSPACE_ROOT','На хосте Ubuntu'],'ДОСТУП ЧЕРЕЗ SSH',tone='purple')
d.card(871,205,290,'Sandbox · /work',['Docker bind этого mount','Сеть контейнеру не нужна'],'ИСПОЛНЯЮЩИЙ КОНТЕЙНЕР',tone='green')
d.arrow('M220 262 H262',both=True);d.arrow('M445 262 H535','SSH',both=True,lx=475,ly=244);d.arrow('M783 262 H871','bind',both=True,lx=809,ly=244)
d.card(535,407,248,'Mount guard',['Владеет FUSE и lease','EOF от helper → cleanup'],'ОТДЕЛЬНЫЙ HOST-ПРОЦЕСС',tone='purple')
d.card(871,407,290,'SSH helper',['Создаёт сессию в Gateway','Управляет guard через pipe'],'ЗАПУСКАЕТСЯ ЧЕРЕЗ SSH',tone='blue')
d.arrow('M658 407 V317','start / stop',lx=675,ly=367);d.arrow('M871 463 H783','pipe',lx=813,ly=448)
d.note(37,402,['Экспортер ограничивает:','• выбранную папку и RO/RW;','• выход через симлинки и .git;','• объём и число файлов.'])
d.note(33,612,['WebDAV идёт внутри обратного SSH-туннеля. На обеих сторонах слушатели доступны на loopback.','SSH helper → Gateway — локальный вызов на Ubuntu для создания/освобождения сессии.','Правки видны в обе стороны. Конфликты проверяются, но полной POSIX-семантики и истории версий нет.'])
views.append(('Папка и SSH','Здесь отдельно показаны SSH-транспорт и серверный helper.',d.save('cp2-mount.svg')))

d=Drawing('Изоляция, отмена и аварийная очистка','Контейнер принадлежит операции. Монтирование и история диалога относятся к сессии.')
d.region(18,105,1164,480,'СЕРВЕР · УПРАВЛЕНИЕ КОНТЕЙНЕРАМИ И МОНТИРОВАНИЕМ','purple')
d.card(42,167,270,'Sandbox manager',['Таймаут, cancel, cleanup','Имеет Docker socket'],'ОСНОВНОЙ КОНТРОЛЛЕР',tone='purple')
d.card(466,167,270,'Docker Engine',['Создать / удалить контейнер','Привилегии на хосте'],'УПРАВЛЕНИЕ РЕСУРСАМИ',tone='slate')
d.card(890,167,270,'Watchdog',['Deadline и mount lease','Имеет Docker socket'],'НЕЗАВИСИМЫЙ ПРОЦЕСС',tone='purple')
d.arrow('M312 223 H466','Docker API',lx=344,ly=207);d.arrow('M890 223 H736','Docker API',lx=771,ly=207)
d.card(466,322,270,'Sandbox',['CPU / RAM / PIDs / время','Без сети и ключей сервера'],'КОНТЕЙНЕР ОПЕРАЦИИ',tone='green');d.arrow('M601 279 V322')
d.card(42,322,270,'SSH helper',['Владеет gateway-сессией'],'УДАЛЁННОЕ ПОДКЛЮЧЕНИЕ',tone='blue',h=94)
d.card(42,463,270,'Mount guard',['EOF → отозвать lease','Остановить rclone и unmount'],'ОЧИСТКА МОНТИРОВАНИЯ',tone='purple');d.arrow('M177 416 V463','control pipe',lx=192,ly=446)
d.card(466,463,270,'FUSE mount + lease',['Снимаются при release','Файлы клиента остаются'],'СЛУЖЕБНЫЕ РЕСУРСЫ',tone='green');d.arrow('M312 519 H466','cleanup',lx=354,ly=502)
d.card(890,322,270,'JSONL-трейсы',['ID, исходы, время, токены','Не журнал восстановления'],'ПИШЕТ HARNESS',tone='slate')
d.note(894,481,['Cancel — не откат файлов.','Сделанная запись остаётся.','Операции с неясным исходом','автоматически не повторяем.'])
d.note(32,622,['При падении manager watchdog проверяет deadline/lease независимо. Он тоже доверяет Docker-хосту.','После перезапуска нет восстановления диалога. Полный отказ хоста — за пределами гарантий cleanup.'])
views.append(('Изоляция и сбои','Кто завершает операцию и кто убирает mount, если основной процесс погиб.',d.save('cp2-cleanup.svg')))

css='''*{box-sizing:border-box}body{margin:0;background:#eef2f7;color:#142b45;font-family:system-ui,sans-serif}header{padding:24px max(24px,calc((100vw - 1240px)/2));background:#152b44;color:#fff}header .eyebrow{font-size:12px;letter-spacing:2px;color:#adc8e6;font-weight:700}h1{font-size:28px;margin:8px 0}header p{margin:0;color:#c7d6e5;font-size:16px;line-height:1.5}.bar{display:flex;gap:16px;justify-content:space-between;align-items:center;margin-bottom:10px}button,a{font:inherit}button{cursor:pointer}#full{border:1px solid #7891ad;background:transparent;color:white;padding:9px 14px;border-radius:9px;white-space:nowrap}nav{display:flex;gap:8px;padding:18px 24px;max-width:1288px;margin:auto;flex-wrap:wrap}nav button{padding:11px 18px;border:1px solid #cad6e4;background:white;border-radius:10px;font-size:16px;color:#3d536b}nav button[aria-selected=true]{background:#215e9d;color:white;border-color:#215e9d}button:focus-visible,a:focus-visible{outline:3px solid #d29935;outline-offset:3px}.sheet{margin:0 auto 14px;max-width:1240px;border:1px solid #d9e2ec;border-radius:18px;box-shadow:0 8px 24px #182e4710;background:#fff;overflow:auto}.sheet svg{display:block;width:100%;min-width:1000px;height:auto}footer{max-width:1240px;margin:16px auto 30px;padding:0 16px;color:#52687d;font-size:14px;line-height:1.6}footer a{color:#215e9d}footer p{margin:5px 0}#caption{font-size:16px;color:#273f58}[hidden]{display:none!important}@media(max-width:700px){header{padding:20px}.bar{align-items:flex-start}h1{font-size:23px}nav{padding:14px;gap:6px}nav button{font-size:14px;padding:9px 12px}.sheet{border-radius:0}footer{padding:0 18px}}@media print{header,nav,footer{display:none}.sheet{display:block!important;break-after:page;box-shadow:none;border:0}.sheet svg{min-width:0;width:100%}}'''
nav=''.join(f'<button id="tab{i}" role="tab" aria-controls="panel{i}" aria-selected="{str(i==0).lower()}" tabindex="{0 if i==0 else -1}">{i+1:02d} · {escape(name)}</button>' for i,(name,_,_) in enumerate(views))
panels=''.join(f'<section class="sheet" id="panel{i}" role="tabpanel" aria-labelledby="tab{i}"'+(' hidden' if i else '')+'>'+svg+'</section>' for i,(_,_,svg) in enumerate(views))
html='''<!doctype html><html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Проект A · понятная архитектура</title><style>CSS</style></head><body><header><div class="eyebrow">ПРОЕКТ A / ЧЕКПОИНТ 2</div><div class="bar"><h1>Как устроен агентный runtime</h1><button id="full">Во весь экран</button></div><p>Одна система — четыре понятных ракурса. Управление, файлы и очистка показаны отдельно.</p></header><nav role="tablist" aria-label="Разделы схемы">NAV</nav>PANELS<footer><p id="caption"></p><p><a id="download" download>Скачать текущую схему SVG</a> · <a href="cp2-system-full.html">Полная схема с масштабом</a> · <a href="../cp2-architecture.md">Подробное описание</a></p><p>Это упрощённые схемы для рассказа. Полная схема сохраняет все связи и компоненты. Работает без интернета.</p></footer><script>
const descriptions=DESCRIPTIONS,files=FILES,tabs=[...document.querySelectorAll('[role=tab]')];let active=0;
function select(i){active=i;tabs.forEach((b,n)=>{b.setAttribute('aria-selected',String(n===i));b.tabIndex=n===i?0:-1;document.getElementById('panel'+n).hidden=n!==i;});document.getElementById('caption').textContent=descriptions[i];document.getElementById('download').href=files[i];}
tabs.forEach((b,i)=>{b.onclick=()=>select(i);b.onkeydown=e=>{let n=i;if(e.key==='ArrowRight')n=(i+1)%tabs.length;else if(e.key==='ArrowLeft')n=(i+tabs.length-1)%tabs.length;else if(e.key==='Home')n=0;else if(e.key==='End')n=tabs.length-1;else return;e.preventDefault();select(n);tabs[n].focus();};});
document.getElementById('full').onclick=async()=>{if(document.fullscreenElement)await document.exitFullscreen();else await document.documentElement.requestFullscreen();};document.addEventListener('fullscreenchange',()=>{document.getElementById('full').textContent=document.fullscreenElement?'Выйти из полного экрана':'Во весь экран';});select(0);
</script></body></html>'''.replace('CSS',css).replace('NAV',nav).replace('PANELS',panels).replace('DESCRIPTIONS',json.dumps([v[1] for v in views],ensure_ascii=False)).replace('FILES',json.dumps(['cp2-overview.svg','cp2-request.svg','cp2-mount.svg','cp2-cleanup.svg']))
# Isolate SVG marker IDs because all four SVGs are embedded in one document.
for i in range(4):
 name=f'panel{i}'
 start=html.index(f'<section class="sheet" id="{name}"');end=html.index('</section>',start)
 chunk=html[start:end].replace('id="arrow"',f'id="arrow{i}"').replace('url(#arrow)',f'url(#arrow{i})')
 html=html[:start]+chunk+html[end:]
old.write_text(html)
print('Created four readable SVG views and tabbed offline viewer; preserved full viewer.')

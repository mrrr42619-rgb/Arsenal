import sys, os, time, threading
sys.path.insert(0,'/home/user')
import config, theme_engine as te, console_ui
console_ui.capture_output()
w = console_ui.start(visible=True)
BG="/home/user/тест/bg.jpg"
ok=[]
def drive():
    time.sleep(1.8)
    for l in ["[Мозг] Нейросеть GigaChat подключена.","[Арсенал] К работе готов, сэр.",
              "[Голос] Офлайн-голос готов: eugene","Слушаю...","Вы: Арсенал что такое парабола",
              "[Арсенал] Парабола — плоская кривая, один из типов конических сечений."]: print(l)
    w.call(lambda: te.update({"bg_mode":"image","bg_path":BG,"bg_dim":45,"bg_blur":3,
        "side_alpha":35,"log_alpha":35,"panel_alpha":40,"card_radius":16,
        "button_style":"pill","button_radius":18,"button_height":38}))
    time.sleep(2.2); os.system("import -window root /home/user/тест/F1.png 2>/dev/null")
    ok.append(("обои в журнале", w.text._wall is not None))
    ok.append(("обои в панели", len(w._glass_photos) > 20))
    # плавность: 60 быстрых шагов
    sc = w._style_widgets["panel_alpha"][0]
    t=time.time()
    for i in range(60):
        w.call(lambda v=i*100/59: sc.set(v)); time.sleep(0.012)
    time.sleep(0.8)
    ok.append((f"60 шагов за {time.time()-t:.1f}с", te.get("panel_alpha")==100))
    # gif
    w.call(lambda: te.update({"bg_mode":"gif","bg_path":"/home/user/тест/bg.gif"}))
    time.sleep(1.6); ok.append(("gif", w._bg.animated))
    w.call(lambda: te.update({"bg_mode":"video","bg_path":"/home/user/тест/bg.mp4"}))
    time.sleep(1.6); ok.append(("видео", w._bg.animated and not w._bg.error))
    w.call(lambda: w._select_tab(3)); time.sleep(1.5)
    os.system("import -window root /home/user/тест/F2.png 2>/dev/null")
    w.call(lambda: te.update({"bg_mode":"color","bg_path":""})); time.sleep(1.5)
    ok.append(("возврат к цвету", w.text._wall is None))
    w.call(w._reset_style); time.sleep(0.8)
    ok.append(("сброс", te.get("accent")=="#2f81f7"))
    for n,g in ok: print(("OK   " if g else "СБОЙ ")+n)
    time.sleep(0.3); w.root.quit()
threading.Thread(target=drive,daemon=True).start()
console_ui.run(); print("DONE")

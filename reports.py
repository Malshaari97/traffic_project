"""Generate downloadable reports entirely in memory."""
from io import BytesIO
from statistics import mean

FIELDS = {"sec":"Second", "count":"Vehicles", "level":"Level", "incoming":"In",
          "outgoing":"Out", "fps":"FPS", "density":"Occupancy (%)",
          "speed":"SUMO m/s", "wait":"SUMO wait (s)", "prediction":"Vehicles +15s"}


def export(kind, rows, source, tracker):
    out = BytesIO()
    last = rows[-1]
    summary = [("Peak vehicles", max(r["count"] for r in rows)),
               ("Total in", last["incoming"]), ("Total out", last["outgoing"]),
               ("Mean FPS", round(mean(r["fps"] for r in rows), 1))]
    label = f"{source[:60]}  /  {tracker}  /  {len(rows)} samples"
    if kind == "xlsx":
        import xlsxwriter
        with xlsxwriter.Workbook(out, {"in_memory": True, "strings_to_formulas": False,
                                       "strings_to_urls": False}) as book:
            title = book.add_format(dict(bg_color="#112D3D", font_color="white", bold=True))
            accent = book.add_format(dict(bg_color="#08796C", font_color="white", bold=True))
            info = book.add_worksheet("Overview")
            info.set_column("A:H", 17)
            info.hide_gridlines(2)
            info.merge_range("A1:H1", "TRIPOLI   /   Traffic session", title)
            info.merge_range("A2:H2", label)
            for i, (name, value) in enumerate(summary):
                info.write(3, i, name, accent)
                info.write(4, i, value)
            info.merge_range("A7:H7", "Forecast is experimental. Blank cells indicate unavailable values.")
            data = book.add_worksheet("Samples")
            data.freeze_panes(1, 1)
            data.set_column("A:J", 17)
            data.write_row(0, 0, FIELDS.values(), title)
            for i, row in enumerate(rows, 1):
                data.write_row(i, 0, [row[key] for key in FIELDS])
            data.autofilter(0, 0, len(rows), len(FIELDS)-1)
            chart = book.add_chart({"type": "line"})
            chart.add_series({"values":["Samples",1,1,len(rows),1],
                              "categories":["Samples",1,0,len(rows),0],
                              "line":{"color":"#008577"}})
            chart.set_title({"name":"Vehicle count by second"})
            chart.set_legend({"none":True})
            info.insert_chart("A9", chart, {"x_scale":1.6})
    else:
        from reportlab.pdfgen.canvas import Canvas
        from reportlab.lib.pagesizes import A4
        c = Canvas(out, pagesize=A4)
        def line(x, y, s, size=11, color="#142F40"):
            c.setFillColor(color)
            c.setFont("Helvetica-Bold" if size>=12 else "Helvetica", size)
            c.drawString(x, y, str(s))
        line(40, 780, "TRIPOLI    /    TRAFFIC OPERATIONS", 12, "#08796C")
        line(40, 735, "Traffic session report", 28)
        line(40, 710, label, 10)
        for i, (name, value) in enumerate(summary):
            line(40+i*130, 650, name)
            line(40+i*130, 614, value, 24)
        line(40, 555, "Vehicles in view", 15)
        peak = max(1, summary[0][1])
        for i in range(5):
            y = 345+i*44
            c.setStrokeColor("#DAE4EB")
            c.line(80,y,550,y)
            line(40,y-4, f"{peak*i/4:g}", 9)
        path = c.beginPath()
        for i,r in enumerate(rows):
            x = 80+470*r["sec"]/max(1,last["sec"])
            y = 345+176*r["count"]/peak
            (path.lineTo if i else path.moveTo)(x,y)
        c.setStrokeColor("#098A79")
        c.setLineWidth(2)
        c.drawPath(path)
        c.setFillColor("#098A79")
        c.circle(x,y,2,fill=1)
        line(80,325,"Start")
        line(480,325,f'{last["sec"]} sec')
        line(40,260,"Final sample",15)
        line(40,231,f'{last["count"]} vehicles   /   {last["level"]} congestion   /   {last["density"]}% estimated occupancy')
        pred = last["prediction"]
        line(40,207, f'Experimental forecast at +15 seconds: {pred} vehicles' if pred is not None else "Forecast unavailable")
        line(40,172,"SUMO speed and wait are simulated. Occupancy is estimated from vehicle count.",10)
        line(40,64,"Traffic Monitor    /    Edition 2",10,"#08796C")
        c.save()
    out.seek(0)
    return out

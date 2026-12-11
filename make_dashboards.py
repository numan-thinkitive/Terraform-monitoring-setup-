import json
CW={"type":"cloudwatch","uid":"cloudwatch"}; PR={"type":"prometheus","uid":"prometheus"}; LK={"type":"loki","uid":"loki"}

def panel(title,type_,ds,targets,x,y,w,h,unit=None,pct=False,**extra):
    d={"unit":unit} if unit else {}
    if pct:
        d.update(unit="percent",min=0,max=100,color={"mode":"thresholds"},thresholds={"mode":"absolute","steps":[
            {"color":"green","value":None},{"color":"orange","value":70},{"color":"red","value":85}]})
    return {"title":title,"type":type_,"datasource":ds,"targets":targets,"gridPos":{"x":x,"y":y,"w":w,"h":h},
            "fieldConfig":{"defaults":d,"overrides":[]},**extra}

def cw(ns,metric,dims,ref="A",stat="Average",label=""):
    return {"refId":ref,"datasource":CW,"queryMode":"Metrics","metricQueryType":0,"metricEditorMode":0,"region":"default",
            "namespace":ns,"metricName":metric,"dimensions":dims,"statistic":stat,"period":"","matchExact":True,"label":label}

def var(name,query,multi=False):
    return {"name":name,"type":"query","datasource":CW,"query":{"refId":name,"region":"default",**query},
            "refresh":2,"multi":multi,"includeAll":multi,"current":{},"sort":1}

def dash(uid,title,panels,variables=(),frm="now-6h",refresh=""):
    for i,p in enumerate(panels): p["id"]=i+1
    json.dump({"uid":uid,"title":title,"panels":panels,"templating":{"list":list(variables)},"time":{"from":frm,"to":"now"},
               "refresh":refresh,"schemaVersion":39},open(f"grafana/dashboards/{uid}.json","w"),indent=1)

# ECS
dv=lambda ns,m,k,f=None:{"queryType":"dimensionValues","namespace":ns,"metricName":m,"dimensionKey":k,"dimensionFilters":f or {}}
S={"ClusterName":"$cluster","ServiceName":"$service"}; C={"ClusterName":"$cluster"}
ps=[]
for i,(t,m,d) in enumerate([("Cluster CPU","CPUUtilization",{**C,"ServiceName":"*"}),("Cluster memory","MemoryUtilization",{**C,"ServiceName":"*"}),
                             ("Service CPU","CPUUtilization",S),("Service memory","MemoryUtilization",S)]):
    q=cw("AWS/ECS",m,d)
    reduce={"reduceOptions":{"calcs":["mean" if i<2 else "lastNotNull"],"values":False}}
    if i<2:
        q.update(metricEditorMode=1,expression=f"AVG(SEARCH('{{AWS/ECS,ClusterName,ServiceName}} ClusterName=\"$cluster\" MetricName=\"{m}\"', 'Average', 300))",id="e1",dimensions={})
    ps.append(panel(t,"gauge",CW,[q],i*6,0,6,7,pct=True,options=reduce))
ps.append(panel("Service CPU and memory trend","timeseries",CW,[cw("AWS/ECS","CPUUtilization",S,"A",label="CPU"),
          cw("AWS/ECS","MemoryUtilization",S,"B",label="Memory")],0,7,12,8,unit="percent"))
dash("sygnal-ecs","Sygnal - ECS",ps,[var("cluster",dv("AWS/ECS","CPUUtilization","ClusterName")),
     var("service",dv("AWS/ECS","CPUUtilization","ServiceName",C))])

# EC2 (node_exporter via Prometheus, no CloudWatch charges)
M='{instance=~"$instance"}'; R='{instance=~"$instance",mountpoint="/"}'; N='{instance=~"$instance",device!~"lo|veth.*|docker.*|br-.*"}'
def prom(expr,legend="{{name}} {{instance}}",ref="A",instant=True):
    return {"refId":ref,"datasource":PR,"expr":expr,"legendFormat":legend,"instant":instant,"range":not instant}
ps=[panel(t,"gauge",PR,[prom(e)],0,i*7,24,7,pct=True) for i,(t,e) in enumerate([
    ("CPU",'100 * (1 - avg by (instance,name) (rate(node_cpu_seconds_total{mode="idle",instance=~"$instance"}[5m])))'),
    ("Memory",f"100 * (1 - node_memory_MemAvailable_bytes{M} / node_memory_MemTotal_bytes{M})"),
    ("Disk /",f"100 * (1 - node_filesystem_avail_bytes{R} / node_filesystem_size_bytes{R})")])]
ps.append(panel("Network in / out","timeseries",PR,[
    prom(f"rate(node_network_receive_bytes_total{N}[5m])","{{name}} in","A",False),
    prom(f"rate(node_network_transmit_bytes_total{N}[5m])","{{name}} out","B",False)],0,21,24,8,unit="Bps"))
iv={"name":"instance","type":"query","datasource":PR,"query":{"query":"label_values(node_uname_info, instance)","refId":"i"},
    "refresh":2,"multi":True,"includeAll":True,"allValue":".+","current":{}}
dash("sygnal-ec2","Sygnal - EC2",ps,[iv],refresh="1m")

# Cost
def pq(expr,legend="",instant=True):
    return [{"refId":"A","datasource":PR,"expr":expr,"legendFormat":legend,"instant":instant,"range":not instant}]
by="sort_desc(topk(10, aws_mtd_cost_usd))"
ps=[panel("Today (so far, UTC)","stat",PR,pq("aws_today_cost_usd"),0,0,8,6,"currencyUSD"),
    panel("Yesterday","stat",PR,pq("aws_yesterday_cost_usd"),8,0,8,6,"currencyUSD"),
    panel("Month to date","stat",PR,pq("sum(aws_mtd_cost_usd)"),16,0,8,6,"currencyUSD"),
    panel("Top services (MTD)","bargauge",PR,pq(by,"{{service}}"),0,6,12,10,"currencyUSD",options={"orientation":"horizontal"}),
    panel("Cost share (MTD)","piechart",PR,pq(by,"{{service}}"),12,6,12,10,"currencyUSD",options={"pieType":"donut"}),
    panel("MTD by service over time","timeseries",PR,pq("aws_mtd_cost_usd","{{service}}",False),0,16,24,9,"currencyUSD")]
dash("sygnal-cost","Sygnal - AWS Cost",ps,frm="now-7d")

# Logs
lv=[{"name":"log_group","type":"query","datasource":LK,"query":{"type":1,"label":"log_group","stream":"","refId":"lg"},
     "refresh":2,"multi":True,"includeAll":True,"allValue":".+","current":{}},
    {"name":"search","type":"textbox","query":"","current":{"text":"","value":""}}]
sel='{log_group=~"$log_group"}'
def lq(e): return [{"refId":"A","datasource":LK,"expr":e}]
ps=[panel("Errors per log group","timeseries",LK,lq(f'sum by (log_group) (count_over_time({sel} |~ "(?i)error|exception" [5m]))'),0,0,24,6),
    panel("Live logs","logs",LK,lq(f'{sel} |~ "(?i)$search"'),0,6,24,20,options={"showTime":True,"wrapLogMessage":True,"sortOrder":"Descending","enableLogDetails":True})]
dash("sygnal-logs","Sygnal - Live Logs",ps,lv,"now-1h","10s")

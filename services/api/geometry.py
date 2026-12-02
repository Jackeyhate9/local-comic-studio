"""Normalized simple polygons, with exact area intersections (no model calls)."""
EPS=1e-9
RECT=[(0,0),(1,0),(1,1),(0,1)]

def cross(a,b,c):return (b[0]-a[0])*(c[1]-a[1])-(b[1]-a[1])*(c[0]-a[0])
def area(p):return sum(a[0]*b[1]-b[0]*a[1] for a,b in zip(p,p[1:]+p[:1]))/2
def on(a,b,p):return abs(cross(a,b,p))<EPS and min(a[0],b[0])-EPS<=p[0]<=max(a[0],b[0])+EPS and min(a[1],b[1])-EPS<=p[1]<=max(a[1],b[1])+EPS
def intersects(a,b,c,d):return (cross(a,b,c)*cross(a,b,d)<-EPS and cross(c,d,a)*cross(c,d,b)<-EPS) or any((on(a,b,c),on(a,b,d),on(c,d,a),on(c,d,b)))
def validate(p):
    if len(p)<3 or len(p)>64 or len(set(p))!=len(p) or abs(area(p))<.0001:raise ValueError('多边形需要不同顶点和有效面积')
    n=len(p)
    for i in range(n):
        for j in range(i+1,n):
            if j==i+1 or (i==0 and j==n-1):continue
            if intersects(p[i],p[(i+1)%n],p[j],p[(j+1)%n]):raise ValueError('多边形边不可相交或接触')
    for i in range(n):
        if abs(cross(p[i-1],p[i],p[(i+1)%n]))<EPS:raise ValueError('相邻顶点不可共线')
    return p
def inside(q,p):
    if any(on(a,b,q) for a,b in zip(p,p[1:]+p[:1])):return True
    x,y=q;result=False
    for a,b in zip(p,p[1:]+p[:1]):
        if (a[1]>y)!=(b[1]>y) and x<(b[0]-a[0])*(y-a[1])/(b[1]-a[1])+a[0]:result=not result
    return result
def triangles(p):
    p=list(p if area(p)>0 else p[::-1]);out=[]
    while len(p)>3:
        for i,b in enumerate(p):
            a=p[i-1];c=p[(i+1)%len(p)]
            if cross(a,b,c)>EPS and not any(inside(q,[a,b,c]) for q in p if q not in (a,b,c)):
                out.append([a,b,c]);p.pop(i);break
        else:raise ValueError('无法三角化多边形')
    return out+[p]
def clip(subject,other):
    for a,b in zip(other,other[1:]+other[:1]):
        source=subject;subject=[]
        if not source:break
        for s,e in zip(source[-1:]+source[:-1],source):
            ds=cross(a,b,s);de=cross(a,b,e)
            if (ds>=-EPS)!=(de>=-EPS):
                t=ds/(ds-de);subject.append((s[0]+t*(e[0]-s[0]),s[1]+t*(e[1]-s[1])))
            if de>=-EPS:subject.append(e)
    return subject
def intersection_area(a,b):return sum(abs(area(v)) for x in triangles(a) for y in triangles(b) if (v:=clip(x,y)))
def points(frame):return [(p.x,p.y) for p in frame.polygon] if frame.polygon else RECT
def page_points(frame):return [(frame.rect.x+x*frame.rect.w,frame.rect.y+y*frame.rect.h) for x,y in points(frame)]
def contains_rect(p,r):
    x,y,w,h=r;q=[(x,y),(x+w,y),(x+w,y+h),(x,y+h)]
    return abs(intersection_area(p,q)-w*h)<1e-6

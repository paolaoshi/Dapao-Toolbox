"""Validated visual polygon selections; no inference or extra dependencies."""
import math
from PIL import Image,ImageDraw

def validate_polygon(points):
    if not isinstance(points,list) or not 3<=len(points)<=64:
        raise ValueError('多边形需要3到64个顶点。')
    if any(not isinstance(p,list) or len(p)!=2 or any(isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v) or not 0<=v<=1 for v in p) for p in points):
        raise ValueError('多边形顶点必须在画面范围内。')
    if len({tuple(p) for p in points})!=len(points):raise ValueError('多边形不能包含重复顶点。')
    def cross(a,b,c):return (b[0]-a[0])*(c[1]-a[1])-(b[1]-a[1])*(c[0]-a[0])
    def on(a,b,c):return abs(cross(a,b,c))<1e-10 and min(a[0],b[0])-1e-10<=c[0]<=max(a[0],b[0])+1e-10 and min(a[1],b[1])-1e-10<=c[1]<=max(a[1],b[1])+1e-10
    def intersects(a,b,c,d):
        u,v,x,y=cross(a,b,c),cross(a,b,d),cross(c,d,a),cross(c,d,b)
        return (u*v<0 and x*y<0) or on(a,b,c) or on(a,b,d) or on(c,d,a) or on(c,d,b)
    n=len(points)
    for i in range(n):
        for j in range(i+1,n):
            if j==i+1 or (i==0 and j==n-1):continue
            if intersects(points[i],points[(i+1)%n],points[j],points[(j+1)%n]):raise ValueError('多边形边线不能交叉，请沿区域边缘依次点击。')
    area=abs(sum(points[i][0]*points[(i+1)%n][1]-points[(i+1)%n][0]*points[i][1] for i in range(n)))/2
    if area<.00001:raise ValueError('多边形面积过小，请重新圈选。')
    return points

def polygon_box(points):
    validate_polygon(points)
    return [min(p[0] for p in points),min(p[1] for p in points),max(p[0] for p in points),max(p[1] for p in points)]

def polygon_mask(size,points):
    validate_polygon(points);w,h=size
    mask=Image.new('L',(w,h),0)
    ImageDraw.Draw(mask).polygon([(min(w-1,round(x*w)),min(h-1,round(y*h))) for x,y in points],fill=255)
    return mask

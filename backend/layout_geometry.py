"""AutoCAM layout component and linked-entity records, revisions 3.05 and 10.05."""
from collections import Counter
from .layout import Layout
import math
import struct

# Size table for serialized drawing entities.
SIZES = {1:32,2:40,3:40,4:32,8:52,10:58,11:42,12:52,13:38,14:42,
         17:102,18:16,19:62,20:44,21:80,22:72,24:190,25:190,26:126,27:128,29:42}


def unpack(data, offset, fmt):
    return struct.unpack_from("<"+fmt,data,offset)


def code(data, offset):
    return data[offset:offset+11].split(b"\0",1)[0].decode("cp1252").strip()


class Reader:
    def __init__(self, data):
        self.data = data
        self.pos = 0

    def take(self,size):
        end = self.pos + size
        if end>len(self.data):
            raise ValueError(f"Truncated LYT at byte {self.pos}.")
        result = self.data[self.pos:end]
        self.pos = end
        return result

    def word(self):
        return unpack(self.take(2),0,"H")[0]

    def nodes(self,first, nested=False):
        result = []
        seen = set()
        ptr = first
        while ptr:
            if ptr in seen:
                raise ValueError("Broken entity list in LYT.")
            seen.add(ptr)
            header = self.take(16)
            kind, = unpack(header,0,"H")
            if kind not in SIZES:
                raise ValueError(f"Unknown LYT entity type {kind} at {self.pos-16}.")
            payload = self.take(SIZES[kind])
            children = []
            words = []
            if kind in (8,29):
                for addr in unpack(payload,32 if kind==8 else 22,"5I"):
                    if addr:
                        words.append(self.take(self.word()).rstrip(b"\0").decode("cp1252",errors="replace"))
            if kind in (10,11):
                if nested:
                    raise ValueError("Unsupported nested LYT path.")
                children = self.nodes(unpack(payload,0,"I")[0],True)
            result.append((kind,payload,words if kind in (8,29) else children))
            ptr, = unpack(header,12,"I")
            if ptr==first:
                break
            if not ptr:
                raise ValueError("Unterminated LYT entity ring.")
        return result

    def components(self):
        self.pos = 696
        rev, = unpack(self.data,0,"d")
        if rev==3.05:
            self.take(246)
        elif rev==10.05:
            for i in range(4):
                if i==2:
                    self.take(2)
                self.take(self.word())
        else:
            raise ValueError(f"Unsupported LYT revision {rev}.")
        self.take(12)
        while True:
            path_record = self.take(98)
            if unpack(path_record,94,"I")[0]==0:
                break
        count = self.word()
        parts = {}
        for i in range(count+1):
            header = self.take(210)
            name = code(header,2)
            lists = [self.nodes(ptr) for ptr in unpack(header,94,"2I")]
            if i==count:
                return parts, lists
            if name in parts:
                raise ValueError(f"Duplicate LYT component {name}.")
            parts[name] = lists


def direction(degrees):
    if not math.isfinite(degrees):
        raise ValueError("Invalid layout angle.")
    a = math.radians(degrees)
    return complex(math.cos(a),math.sin(a))


def placements(kind, data):
    """Instance origin, local X and local Y, including the two mirror flags."""
    x,y = unpack(data,16,"2d")
    if kind==20:
        rotation, = unpack(data,32,"d")
        copies = [(complex(x,y),rotation)]
        my,mx = unpack(data,40,"2H")
    elif kind==21:
        dx,dy,ax,ay,rotation = unpack(data,32,"5d")
        nx,ny,my,mx = unpack(data,72,"4H")
        if nx*ny>100000:
            raise ValueError("Layout array exceeds the supported instance count.")
        copies = ((complex(x,y)+i*dx*direction(ax)+j*dy*direction(ay),rotation)
                  for j in range(ny) for i in range(nx))
    else:
        radius,start,step,rotation = unpack(data,32,"4d")
        n,my,mx,rotate = unpack(data,64,"4H")
        copies = ((complex(x,y)+radius*direction(start+i*step),rotation+(i*step if rotate else 0))
                  for i in range(n))
    for origin,angle in copies:
        axis = direction(angle)
        def mirror(v):
            return complex(-v.real if mx else v.real,-v.imag if my else v.imag)
        yield origin,mirror(axis),mirror(1j*axis)


class Drawing:
    """Expand the placed components. Unplaced library definitions stay separate."""
    def __init__(self,data):
        if len(data)<1100 or data[-36:-25]!=b"Carrier 16\0":
            raise ValueError("Expected a Carrier 16 AutoCAM layout.")
        records = Layout.station_table(data)
        reader = Reader(data)
        self.parts,self.root = reader.components()
        end = len(data)-438-50*len(records)-6
        reader.take(2)
        head, = unpack(reader.take(4),0,"I")
        while head:
            head, = unpack(reader.take(92),84,"I")
        if reader.pos!=end:
            raise ValueError("LYT component and station table boundaries disagree.")
        self.render(self.root)

    def render(self,lists):
        self.hits = []
        self.lines = []
        self.arcs = []
        self.annotations = []
        self.unhandled = Counter()
        self.visits = 0
        self.expand(lists,0j,1+0j,1j,())

    def expand(self,lists,origin,ex,ey,stack):
        def vector(p):
            return p.real*ex+p.imag*ey
        def point(p):
            return origin+vector(p)
        for nodes in lists:
            for kind,d,extra in nodes:
                self.visits += 1
                if self.visits>500000:
                    raise ValueError("Layout component expansion exceeds the supported limit.")
                if kind in (20,21,22):
                    name = code(d,0)
                    for centre,ax,ay in placements(kind,d):
                        if name in self.parts:
                            if name in stack or len(stack)>64:
                                raise ValueError("Recursive LYT component "+name)
                            self.expand(self.parts[name],point(centre),vector(ax),vector(ay),stack+(name,))
                        else:
                            self.hits.append((name,point(centre),vector(ax),vector(ay)))
                elif kind in (1,4):
                    x,y,u,v = unpack(d,0,"4d")
                    self.lines.append((point(complex(x,y)),point(complex(u,v))))
                elif kind in (2,3):
                    x,y,r,a,b = unpack(d,0,"5d")
                    self.arcs.append((point(complex(x,y)),r,a,b,ex,ey))
                elif kind==8:
                    self.annotations.append((point(complex(*unpack(d,0,"2d"))),extra))
                else:
                    self.unhandled[kind]+=1

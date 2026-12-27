"""Project WildFire resource declarations onto the 14.4.1 runtime."""
import json
from xml.etree import ElementTree as ET


def materialize(res,stock,original):
    import packed_xml as px

    def unpack(node, current):
        for name,kind,data in node['children']:
            leaf = ET.SubElement(current,name)
            if isinstance(data,dict):
                unpack(data,leaf)
            val=px.value(data,kind)
            if val is not None:
                if isinstance(val,bool): val=str(val).lower()
                if isinstance(val,list): val=' '.join(map(str,val))
                leaf.text=str(val)

    root=ET.Element('resources.xml')
    unpack(px.read(original),root)
    ose=ET.parse(stock/'resources.xml').getroot()
    changes={}

    def fill(project,defaults,base):
        names=set(child.tag for child in project)
        for child in defaults:
            name=base+child.tag
            if child.tag not in names:
                project.append(child)
                changes[name]='OSE default'
            elif len(child):
                fill(project.find(child.tag),child,name+'/')
            elif child.tag=='shaderIncludePaths':
                # SRC: OSE lib/moo/effect_includes.cpp uses ';'. The X9
                # list lacks terrain_common.fxh used by flora/flora2.fx.
                target=project.find(child.tag)
                paths=[p.strip() for p in (target.text+';'+child.text).split(';') if p.strip()]
                combined=';'.join(dict.fromkeys(paths))
                if target.text!=combined:
                    changes[name]={'source':target.text,'binding':combined}
                    target.text=combined
            elif child.tag in ('loadingScreen','notFoundBmp'):
                value=child.text.strip()
                target=project.find(child.tag)
                if not (res/target.text.strip()).exists() and (res/value).exists():
                    changes[name]={'source':target.text,'binding':value}
                    target.text=value

    fill(root,ose,'')
    # SRC: OSE lib/romp/forward_decal.cpp requires a material descriptor.
    # The engine distribution provides the effect, but no descriptor.
    sticker=res/'system/materials/sticker.mfm'
    if not sticker.exists():
        sticker.parent.mkdir(parents=True,exist_ok=True)
        sticker.write_text('<material><fx>shaders/std_effects/forward_decal.fx</fx>'
                           '<collisionFlags>0</collisionFlags><materialKind>0</materialKind></material>')
    changes['system/materials/sticker.mfm']='OSE forward decal material'
    ET.indent(root)
    merged=ET.tostring(root,encoding='utf8',xml_declaration=False)
    ET.fromstring(merged)
    (res/'resources.x9.packed').write_bytes(original)
    (res/'resources.xml').write_bytes(merged)
    (res/'ose-bindings.json').write_text(json.dumps(changes,indent=2,sort_keys=True),encoding='utf8')


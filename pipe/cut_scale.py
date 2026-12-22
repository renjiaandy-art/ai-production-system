"""下料 DXF 的毫米标注设置和下发前检查。此处不缩放图元。"""
import math


def new_cut_drawing():
    """建立毫米模型。禁止继承以米绘制、以厘米标注的模板。"""
    import ezdxf
    doc = ezdxf.new('R2007', setup=False, units=4)
    return metric_settings(doc)


def metric_settings(doc):
    """新建毫米图纸的统一设置。输入几何须已是毫米，禁止用它猜测外来文件单位。"""
    doc.units = 4
    doc.header['$DIMSTYLE'] = doc.header['$TEXTSTYLE'] = 'Standard'
    doc.header['$LUNITS'] = 2
    doc.header['$LUPREC'] = 4
    doc.header['$MEASUREMENT'] = doc.header['$TILEMODE'] = 1
    doc.modelspace().block_record.dxf.units = 4
    style = doc.dimstyles.get('Standard')
    settings = dict(dimlfac=1.0, dimscale=1.0, dimalt=0, dimaltf=1.0,
                    dimdec=4, dimrnd=0.0, dimzin=8, dimlunit=2, dimdsep=46,
                    dimtxt=2.5, dimasz=2.5, dimtxsty='Standard')
    for name, value in settings.items():
        doc.header['$' + name.upper()] = value
        setattr(style.dxf, name, value)
    # setup=True 自带一组以米为模型单位、以厘米标注的样式，默认倍率为 100。
    for ds in doc.dimstyles:
        for key in ('dimlfac', 'dimscale', 'dimalt', 'dimaltf', 'dimrnd', 'dimlunit'):
            setattr(ds.dxf, key, settings[key])
    for layout in doc.layouts:
        layout.dxf.plot_paper_units = 1
        layout.dxf.scale_numerator = layout.dxf.scale_denominator = 1.0
        layout.dxf.unit_factor = 1.0
        layout.dxf.standard_scale_type = 16
    return doc


def new_metric_sheet():
    import ezdxf
    return metric_settings(ezdxf.new('R2007', setup=True, units=4))


def check_cut_scale(path, row):
    """在已签审的几何和文件校验值之外，检查模型空间、标注和下料外形。"""
    import ezdxf
    from ezdxf import bbox

    def check(ok, reason):
        if not ok:
            raise ValueError(f'{path.name} 下料图复核失败，{reason}')

    doc = ezdxf.readfile(path)
    header, model = doc.header, doc.modelspace()
    check(doc.dxfversion == 'AC1021' and doc.units == model.block_record.dxf.units == 4
          and header.get('$MEASUREMENT') == header.get('$TILEMODE') == 1,
          '需要 AutoCAD 2007 毫米模型空间')
    check(header.get('$DIMSTYLE') in doc.dimstyles, '找不到当前标注样式')
    values = dict(dimlfac=1, dimscale=1, dimalt=0, dimrnd=0, dimlunit=2)
    for key, value in values.items():
        check(header.get('$' + key.upper()) == value, '文件头 ' + key.upper() + ' 异常')
        for style in doc.dimstyles:
            check(getattr(style.dxf, key) == value, style.dxf.name + ' 的 ' + key.upper() + ' 异常')
    check(not any(len(b) for b in doc.blocks if b.name.casefold() != '*model_space'),
          '存在额外图块或图纸空间图元')
    check(len(model) == row['n'] and len(model) > 0, '图元数量不符')
    if row.get('marks'):
        from hole_marks import check_marks
        model = check_marks(doc, row['stem'], row['marks'])
    for e in model:
        check(e.dxftype() in ('LINE', 'CIRCLE', 'ARC', 'LWPOLYLINE')
              and e.dxf.layer in ('0', 'CUT') and e.dxf.color in (7, 256)
              and doc.layers.get(e.dxf.layer).color == 7, '存在非切割图元或图层')
    from cut_output import geometry
    geometry(model)
    size = bbox.extents(model).size
    for axis, actual, expected in [('X', size.x, row['w']), ('Y', size.y, row['l'])]:
        check(expected > 0 and math.isclose(actual, expected, abs_tol=0.0001, rel_tol=0),
              f'{axis} 外形实测 {actual:g} mm，清单为 {expected:g} mm')

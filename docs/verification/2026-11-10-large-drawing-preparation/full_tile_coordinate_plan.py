"""Full-page integer geometry only; never renders or sends a PDF."""
import hashlib
import json
from fractions import Fraction
from pathlib import Path

def ceil_fraction(v):
    return -(-v.numerator // v.denominator)

def axis(extent, side=1792, overlap=320):
    if type(extent) is not int or extent < 1 or not 0 <= overlap < side:
        raise ValueError("Invalid geometry")
    starts = [0]
    while starts[-1]+side < extent:
        starts.append(starts[-1]+side-overlap)
    edges = [0]+[s+overlap//2 for s in starts[1:]]+[extent]
    return [{"start":s,"end":min(s+side,extent),"core_start":edges[i],
             "core_end":edges[i+1]} for i,s in enumerate(starts)]

def validate_axis(intervals, extent):
    assert intervals[0]["start"] == intervals[0]["core_start"] == 0
    assert intervals[-1]["end"] == intervals[-1]["core_end"] == extent
    for i,a in enumerate(intervals):
        assert 0 <= a["start"] <= a["core_start"] < a["core_end"] <= a["end"] <= extent
        if i:
            assert a["start"] <= intervals[i-1]["end"]
            assert a["core_start"] == intervals[i-1]["core_end"]
    assert sum(a["core_end"]-a["core_start"] for a in intervals) == extent

def make(metadata_bytes):
    sources=json.loads(metadata_bytes)
    pages=[]
    for src in sources:
        assert src["rotation"]==0 and Fraction(src["user_unit"])==1
        left,bottom,right,top=map(Fraction,src["crop_box_pt_decimal"])
        assert left < right and bottom < top
        w=ceil_fraction((right-left)*Fraction(200,72))
        h=ceil_fraction((top-bottom)*Fraction(200,72))
        assert (w,h)==(12571,13427)
        xs,ys=axis(w),axis(h)
        validate_axis(xs,w);validate_axis(ys,h)
        out=[]
        for row,y in enumerate(ys):
            for col,x in enumerate(xs):
                b=[x["start"],y["start"],x["end"],y["end"]]
                pdf=[left+Fraction(b[0]*72,200),max(bottom,top-Fraction(b[3]*72,200)),
                     min(right,left+Fraction(b[2]*72,200)),top-Fraction(b[1]*72,200)]
                assert left <= pdf[0] < pdf[2] <= right
                assert bottom <= pdf[1] < pdf[3] <= top
                width,height=b[2]-b[0],b[3]-b[1]
                tokens=((width+27)//28)*((height+27)//28)
                assert max(width,height)<=2576 and tokens<=4784
                out.append({"tile_id":src["alias"]+"-r"+str(row)+"-c"+str(col),
                    "row":row,"column":col,"crop_bbox_px_half_open":b,
                    "core_bbox_px_half_open":[x["core_start"],y["core_start"],x["core_end"],y["core_end"]],
                    "expected_image_px":[width,height],"visual_tokens":tokens,
                    "pdf_clip_bbox_pt_exact_rational":[str(v) for v in pdf],
                    "rendered":False})
        assert len(out)==81
        assert sum((t["core_bbox_px_half_open"][2]-t["core_bbox_px_half_open"][0])*
                   (t["core_bbox_px_half_open"][3]-t["core_bbox_px_half_open"][1]) for t in out)==w*h
        # Cartesian axes certify no uncovered vertical/horizontal strips, including four edges.
        pages.append({"source_alias":src["alias"],"source_sha256":src["source_sha256"],
           "page_index":src["page_index"],"crop_box_pt_decimal":src["crop_box_pt_decimal"],
           "rotation":0,"user_unit":"1","expected_pixel_extent":[w,h],
           "exact_unrounded_pixel_extent":[str((right-left)*Fraction(200,72)),str((top-bottom)*Fraction(200,72))],
           "grid":[len(xs),len(ys)],"tile_count":len(out),"tile_coordinates":out,
           "core_area_px":w*h,"expected_geometric_coverage":True,
           "all_four_edges_geometrically_covered":True,
           "actual_full_render_coverage_verified":False})
    return {"schema_version":"large-drawing-full-tile-plan-v1",
       "source_metadata_sha256":hashlib.sha256(metadata_bytes).hexdigest(),
       "dpi":200,"tile_side_px":1792,"overlap_px":320,"stride_px":1472,
       "pixel_convention":"top-left origin; [x0,y0,x1,y1) integer half-open; raster extent ceil(exact PDF size*dpi/72)",
       "pdf_convention":"bottom-left coordinates; clipped to exact CropBox; rational strings avoid binary float",
       "edge_padding":"ceil raster edge may extend past exact PDF edge by less than one pixel; PDF clip is clamped",
       "core_ownership":"split overlap at midpoint; Cartesian disjoint cores partition whole expected raster",
       "total_tile_count":sum(p["tile_count"] for p in pages),"pages":pages,
       "actual_full_render_coverage_verified":False,"executable":False,
       "no_pdf_render_or_external_calls":True}

def main():
    p=Path(__file__).resolve().parent
    result=make((p/"source-metadata.json").read_bytes())
    (p/"full-tile-coordinate-plan.json").write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n")
    return result
if __name__=="__main__":
    r=main()
    print(json.dumps({"tiles":r["total_tile_count"],"pages":len(r["pages"]),"actual_full_render_coverage_verified":False}))

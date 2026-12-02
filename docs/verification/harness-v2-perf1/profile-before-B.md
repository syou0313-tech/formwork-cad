# 棟 B 修正前の関数別測定

各段で累積時間と関数単独の時間を上位 30 件ずつ掲載する。子関数や外部処理を待った時間は親関数の累積時間にも入る。

## S2

### 累積時間

```text
         1113303875 function calls (727207729 primitive calls) in 485.381 seconds

   Ordered by: cumulative time
   List reduced from 5228 to 30 due to restriction <30>

   ncalls  tottime  percall  cumtime  percall filename:lineno(function)
        1    0.000    0.000  485.488  485.488 <frozen runpy>:262(run_path)
        1    0.000    0.000  485.486  485.486 <frozen runpy>:91(_run_module_code)
        1    0.000    0.000  485.486  485.486 <frozen runpy>:65(_run_code)
    874/1    0.025    0.000  485.486  485.486 {built-in method builtins.exec}
        1    0.000    0.000  485.486  485.486 run_answers.py:1(<module>)
        1    0.000    0.000  485.481  485.481 run_answers.py:148(main)
        1    0.924    0.924  485.478  485.478 run_answers.py:115(_run_one)
        1    0.001    0.001  484.502  484.502 pipeline.py:653(run_stage)
       11    1.277    0.116  483.317   43.938 profile_stage.py:21(measured)
6556/6553    0.204    0.000  240.666    0.037 {method 'acquire' of '_thread.lock' objects}
        1    0.000    0.000  240.462  240.462 pipeline_ai.py:406(__exit__)
        1    0.000    0.000  240.462  240.462 threading.py:1115(join)
        1    0.000    0.000  240.462  240.462 threading.py:1153(_wait_for_tstate_lock)
        1    0.000    0.000  240.462  240.462 threading.py:1016(_bootstrap)
        1    0.000    0.000  240.462  240.462 threading.py:1056(_bootstrap_inner)
        1    0.000    0.000  240.462  240.462 threading.py:999(run)
        1    0.000    0.000  240.461  240.461 pipeline_ai.py:395(worker)
        1    0.009    0.009  238.054  238.054 pipeline.py:301(_execute)
        3    0.000    0.000  233.938   77.979 pipeline.py:46(save_json)
        3   27.999    9.333  233.937   77.979 __init__.py:120(dump)
 62378690   12.057    0.000  178.841    0.000 encoder.py:414(_iterencode)
267628050/62378690   51.795    0.000  166.785    0.000 encoder.py:334(_iterencode_dict)
     2712    0.075    0.000  161.294    0.059 run_answers.py:62(measure_note)
242292927/62363912   80.648    0.000  155.086    0.000 encoder.py:278(_iterencode_list)
        1    0.008    0.008  118.768  118.768 pipeline.py:68(_raw_pages)
        1    0.015    0.015  107.652  107.652 s0_intake.py:628(extract_pages)
     2712    0.112    0.000   94.911    0.035 s2_notes.py:58(_ask)
       71   18.354    0.259   76.759    1.081 s0_intake.py:480(scan_page_svg)
      343    0.004    0.000   68.924    0.201 subprocess.py:1165(communicate)
      343    0.294    0.001   68.920    0.201 subprocess.py:2062(_communicate)
```

### 関数単独の時間

```text
         1113303875 function calls (727207729 primitive calls) in 485.381 seconds

   Ordered by: internal time
   List reduced from 5228 to 30 due to restriction <30>

   ncalls  tottime  percall  cumtime  percall filename:lineno(function)
242292927/62363912   80.648    0.000  155.086    0.000 encoder.py:278(_iterencode_list)
267628050/62378690   51.795    0.000  166.785    0.000 encoder.py:334(_iterencode_dict)
     1049   35.615    0.034   35.615    0.034 {built-in method time.sleep}
    93096   31.104    0.000   31.104    0.000 {method 'poll' of 'select.poll' objects}
        3   27.999    9.333  233.937   77.979 __init__.py:120(dump)
       71   18.354    0.259   76.759    1.081 s0_intake.py:480(scan_page_svg)
138108866/138108567   17.328    0.000   19.067    0.000 {built-in method builtins.isinstance}
 26923550   15.058    0.000   15.058    0.000 encoder.py:224(floatstr)
 62378693   13.632    0.000   27.096    0.000 tempfile.py:636(func_wrapper)
 62378691   13.464    0.000   13.464    0.000 {method 'write' of '_io.TextIOWrapper' objects}
 62378690   12.057    0.000  178.841    0.000 encoder.py:414(_iterencode)
  1032608   10.955    0.000   25.256    0.000 s0_intake.py:425(_path_points)
     3934   10.598    0.003   10.598    0.003 {method 'encode' of 'ImagingEncoder' objects}
    21803    8.502    0.000    8.502    0.000 decoder.py:343(raw_decode)
  1372955    8.203    0.000    8.203    0.000 {method 'findall' of 're.Pattern' objects}
 33973985    6.984    0.000    6.984    0.000 {method 'get' of 'dict' objects}
    24460    6.861    0.000    6.861    0.000 {method 'feed' of 'xml.etree.ElementTree.XMLParser' objects}
      353    6.772    0.019   22.143    0.063 s0_intake.py:761(_pairs_on_axis)
  1327529    5.412    0.000    8.377    0.000 s0_intake.py:742(<genexpr>)
       66    4.648    0.070    7.803    0.118 s2_grid.py:180(chain_lines)
     2332    4.532    0.002    5.777    0.002 s2_grid.py:86(figure_raw)
 29152458    4.253    0.000    4.253    0.000 {method 'append' of 'list' objects}
  7777444    3.193    0.000   11.675    0.000 {built-in method builtins.min}
    15384    3.002    0.000    7.765    0.001 s0_intake.py:686(_polygon_stops)
9503248/9490762    2.941    0.000    3.016    0.000 {built-in method builtins.max}
  1371283    2.728    0.000    8.143    0.000 s0_intake.py:399(_matrix)
 10155492    2.434    0.000    2.434    0.000 s0_intake.py:693(<genexpr>)
        1    2.335    2.335    4.377    4.377 s1_page_roles.py:2109(ai_question_ledger)
  8223114    2.243    0.000    2.243    0.000 {built-in method _json.encode_basestring}
22360303/22358452    2.231    0.000    2.231    0.000 {built-in method builtins.len}
```


## S4

### 累積時間

```text
         1031842518 function calls (833908251 primitive calls) in 411.617 seconds

   Ordered by: cumulative time
   List reduced from 5084 to 30 due to restriction <30>

   ncalls  tottime  percall  cumtime  percall filename:lineno(function)
      123    0.009    0.000  640.281    5.206 threading.py:1115(join)
      123    0.011    0.000  624.341    5.076 threading.py:1153(_wait_for_tstate_lock)
7621/1858    0.067    0.000  447.201    0.241 {method 'acquire' of '_thread.lock' objects}
 1248/763    1.391    0.001  411.844    0.540 run_answers.py:78(measure_match)
        1    0.000    0.000  411.759  411.759 <frozen runpy>:262(run_path)
        1    0.000    0.000  411.757  411.757 <frozen runpy>:91(_run_module_code)
        1    0.000    0.000  411.757  411.757 <frozen runpy>:65(_run_code)
    874/1    0.022    0.000  411.757  411.757 {built-in method builtins.exec}
        1    0.000    0.000  411.757  411.757 run_answers.py:1(<module>)
        1    0.000    0.000  411.754  411.754 run_answers.py:148(main)
        1    1.731    1.731  411.752  411.752 run_answers.py:115(_run_one)
        1    0.000    0.000  409.988  409.988 pipeline.py:653(run_stage)
    18/15    0.595    0.033  409.551   27.303 profile_stage.py:22(measured)
 1515/200    0.002    0.000  397.816    1.989 _base.py:612(result_iterator)
 1492/197    0.008    0.000  397.815    2.019 _base.py:314(_result_or_cancel)
 1513/198    0.011    0.000  397.811    2.009 _base.py:428(result)
 1531/205    0.083    0.000  397.719    1.940 threading.py:323(wait)
        1    0.000    0.000  296.937  296.937 pipeline_ai.py:406(__exit__)
    123/1    0.018    0.000  296.936  296.936 threading.py:1016(_bootstrap)
    123/1    0.017    0.000  296.936  296.936 threading.py:1056(_bootstrap_inner)
    123/1    0.031    0.000  296.936  296.936 threading.py:999(run)
        1    0.000    0.000  296.936  296.936 pipeline_ai.py:395(worker)
        1    0.055    0.055  295.972  295.972 pipeline.py:301(_execute)
       23    0.003    0.000  259.279   11.273 _base.py:646(__exit__)
       23    0.005    0.000  259.042   11.263 thread.py:219(shutdown)
33754374/11584808   48.903    0.000  217.233    0.000 s4_stage.py:106(_span_distance)
        1    0.195    0.195  188.713  188.713 s4_stage.py:1370(run_stage)
 1248/457    5.746    0.005  182.844    0.400 s4_stage.py:491(_leader_lines)
        1    0.000    0.000  153.564  153.564 s4_stage.py:48(run_floors)
      7/2    0.008    0.001  153.536   76.768 s4_stage.py:51(run)
```

### 関数単独の時間

```text
         1031842518 function calls (833908251 primitive calls) in 411.617 seconds

   Ordered by: internal time
   List reduced from 5084 to 30 due to restriction <30>

   ncalls  tottime  percall  cumtime  percall filename:lineno(function)
33754374/11584808   48.903    0.000  217.233    0.000 s4_stage.py:106(_span_distance)
150508090/37166007   33.492    0.000   60.631    0.000 encoder.py:334(_iterencode_dict)
      968   31.475    0.033   31.475    0.033 {built-in method time.sleep}
110004830/109817703   23.396    0.000   23.383    0.000 {built-in method builtins.max}
  4215654   19.275    0.000   31.430    0.000 s0_intake.py:1628(owner_of)
73133484/37164727   16.959    0.000   53.519    0.000 encoder.py:278(_iterencode_list)
40848/4739   15.683    0.000    5.241    0.001 s4_geometry.py:93(_pairs)
        3   14.723    4.908   95.137   31.712 __init__.py:120(dump)
       71   14.269    0.201   67.161    0.946 s0_intake.py:480(scan_page_svg)
      205   12.693    0.062   12.693    0.062 decoder.py:343(raw_decode)
  1032608   10.270    0.000   23.528    0.000 s0_intake.py:425(_path_points)
106662511   10.054    0.000   10.054    0.000 s0_intake.py:1467(_centre_in)
18218867/13309922    9.108    0.000   80.548    0.000 s4_stage.py:496(at_label)
41786275/41780860    8.283    0.000    8.323    0.000 {built-in method builtins.min}
67696484/55753283    8.148    0.000  151.966    0.000 s4_geometry.py:16(dot)
  1372944    7.629    0.000    7.629    0.000 {method 'findall' of 're.Pattern' objects}
 37166010    7.090    0.000   12.996    0.000 tempfile.py:636(func_wrapper)
 37166007    6.788    0.000   67.418    0.000 encoder.py:414(_iterencode)
47602816/47602517    5.988    0.000    9.175    0.000 {built-in method builtins.isinstance}
    24460    5.943    0.000    5.943    0.000 {method 'feed' of 'xml.etree.ElementTree.XMLParser' objects}
 37166008    5.906    0.000    5.906    0.000 {method 'write' of '_io.TextIOWrapper' objects}
 1248/457    5.746    0.005  182.844    0.400 s4_stage.py:491(_leader_lines)
 33781734    4.829    0.000    4.829    0.000 {built-in method math.hypot}
33796463/29426414    4.107    0.000   35.304    0.000 s4_geometry.py:20(normal)
18697429/16503087    3.921    0.000   42.562    0.000 {built-in method builtins.all}
 21196080    3.616    0.000    3.616    0.000 {method 'get' of 'dict' objects}
 1248/763    3.504    0.003   35.231    0.046 s4_stage.py:114(match_symbol)
 24841866    3.467    0.000    3.467    0.000 {method 'append' of 'list' objects}
19404166/17419271    3.192    0.000   29.955    0.000 s4_stage.py:497(<genexpr>)
 2425/247    3.168    0.001    3.172    0.013 <frozen abc>:121(__subclasscheck__)
```


## S5

### 累積時間

```text
         434791178 function calls (362829821 primitive calls) in 324.770 seconds

   Ordered by: cumulative time
   List reduced from 5009 to 30 due to restriction <30>

   ncalls  tottime  percall  cumtime  percall filename:lineno(function)
1163/1131    0.006    0.000  473.745    0.419 {method 'acquire' of '_thread.lock' objects}
        9    0.000    0.000  473.504   52.612 threading.py:1115(join)
        9    0.000    0.000  473.503   52.611 threading.py:1153(_wait_for_tstate_lock)
        1    0.000    0.000  324.858  324.858 <frozen runpy>:262(run_path)
        1    0.000    0.000  324.857  324.857 <frozen runpy>:91(_run_module_code)
        1    0.000    0.000  324.857  324.857 <frozen runpy>:65(_run_code)
    865/1    0.022    0.000  324.857  324.857 {built-in method builtins.exec}
        1    0.000    0.000  324.857  324.857 run_answers.py:1(<module>)
        1    0.000    0.000  324.853  324.853 run_answers.py:148(main)
        1    2.139    2.139  324.851  324.851 run_answers.py:115(_run_one)
        1    0.000    0.000  322.680  322.680 pipeline.py:653(run_stage)
    20/17    0.611    0.031  322.623   18.978 profile_stage.py:22(measured)
        1    0.000    0.000  259.961  259.961 pipeline_ai.py:406(__exit__)
      9/1    0.000    0.000  259.960  259.960 threading.py:1016(_bootstrap)
      9/1    0.000    0.000  259.960  259.960 threading.py:1056(_bootstrap_inner)
      9/1    0.000    0.000  259.960  259.960 threading.py:999(run)
        1    0.000    0.000  259.960  259.960 pipeline_ai.py:395(worker)
        1    0.051    0.051  259.327  259.327 pipeline.py:301(_execute)
89035/73990    0.319    0.000  236.024    0.003 {built-in method builtins.any}
        1    0.352    0.352  150.432  150.432 s5_stage.py:1438(run_stage)
574279/123345    3.058    0.000  113.198    0.001 s5_stage.py:316(<genexpr>)
643878/248132    1.104    0.000  112.170    0.000 base.py:332(distance)
2827627/863371    9.965    0.000  111.055    0.000 decorators.py:62(wrapped)
        2    0.003    0.001  109.859   54.930 s5_stage.py:1503(collect)
    17/12    0.005    0.000  109.848    9.154 s5_stage.py:1493(read)
    17/12    0.008    0.000  109.824    9.152 s5_stage.py:288(_support_drafts)
        1    0.007    0.007  108.843  108.843 pipeline.py:68(_raw_pages)
       20    0.001    0.000  107.000    5.350 threading.py:323(wait)
        1    0.000    0.000  106.776  106.776 _base.py:646(__exit__)
        1    0.000    0.000  106.776  106.776 thread.py:219(shutdown)
```

### 関数単独の時間

```text
         434791178 function calls (362829821 primitive calls) in 324.770 seconds

   Ordered by: internal time
   List reduced from 5009 to 30 due to restriction <30>

   ncalls  tottime  percall  cumtime  percall filename:lineno(function)
      971   31.642    0.033   31.642    0.033 {built-in method time.sleep}
643878/248132   23.072    0.000    6.414    0.000 measurement.py:47(distance)
737178/459257   21.408    0.000   10.809    0.000 creation.py:79(linestrings)
795509/415920   20.286    0.000    7.834    0.000 creation.py:34(points)
  4215654   18.883    0.000   30.772    0.000 s0_intake.py:1628(owner_of)
       26   16.470    0.633   16.470    0.633 decoder.py:343(raw_decode)
       71   14.109    0.199   66.901    0.942 s0_intake.py:480(scan_page_svg)
62135925/12670798   13.279    0.000   23.174    0.000 encoder.py:334(_iterencode_dict)
  1032608   10.131    0.000   23.521    0.000 s0_intake.py:425(_path_points)
2827627/863371    9.965    0.000  111.055    0.000 decorators.py:62(wrapped)
106662511    9.743    0.000    9.743    0.000 s0_intake.py:1467(_centre_in)
  1372944    7.754    0.000    7.754    0.000 {method 'findall' of 're.Pattern' objects}
29796529/12669492    6.501    0.000   20.801    0.000 encoder.py:278(_iterencode_list)
    24460    5.998    0.000    5.998    0.000 {method 'feed' of 'xml.etree.ElementTree.XMLParser' objects}
       22    5.083    0.231    5.083    0.231 encoder.py:205(iterencode)
        3    5.020    1.673   34.965   11.655 __init__.py:120(dump)
30982255/30981956    4.834    0.000    8.635    0.000 {built-in method builtins.isinstance}
 2381/246    3.796    0.002    3.801    0.015 <frozen abc>:121(__subclasscheck__)
  1747/13    3.686    0.002    8.333    0.641 <frozen importlib._bootstrap>:480(_call_with_frames_removed)
151631/145550    3.500    0.000    3.249    0.000 predicates.py:626(covers)
 23866367    3.309    0.000    3.309    0.000 {method 'append' of 'list' objects}
574279/123345    3.058    0.000  113.198    0.001 s5_stage.py:316(<genexpr>)
795509/415830    3.022    0.000   98.977    0.000 point.py:52(__new__)
85343/33311    2.926    0.000    0.975    0.000 predicates.py:41(has_z)
27858488/27856650    2.884    0.000    2.898    0.000 {built-in method builtins.len}
737178/459255    2.831    0.000   78.198    0.000 linestring.py:38(__new__)
 12670801    2.480    0.000    4.538    0.000 tempfile.py:636(func_wrapper)
  1371283    2.478    0.000    7.411    0.000 s0_intake.py:399(_matrix)
       27    2.271    0.084    3.508    0.130 {method 'read' of '_io.TextIOWrapper' objects}
 11313501    2.241    0.000    2.241    0.000 {method 'get' of 'dict' objects}
```


## S6

### 累積時間

```text
         428946557 function calls (357293246 primitive calls) in 250.951 seconds

   Ordered by: cumulative time
   List reduced from 5188 to 30 due to restriction <30>

   ncalls  tottime  percall  cumtime  percall filename:lineno(function)
        1    0.000    0.000  251.028  251.028 <frozen runpy>:262(run_path)
        1    0.000    0.000  251.026  251.026 <frozen runpy>:91(_run_module_code)
        1    0.000    0.000  251.026  251.026 <frozen runpy>:65(_run_code)
    874/1    0.025    0.000  251.026  251.026 {built-in method builtins.exec}
        1    0.000    0.000  251.026  251.026 run_answers.py:1(<module>)
        1    0.000    0.000  251.022  251.022 run_answers.py:148(main)
        1    2.173    2.173  251.020  251.020 run_answers.py:115(_run_one)
        1    0.000    0.000  248.814  248.814 pipeline.py:653(run_stage)
    21/18    0.630    0.030  248.765   13.820 profile_stage.py:22(measured)
1055/1052    0.008    0.000  176.861    0.168 {method 'acquire' of '_thread.lock' objects}
        1    0.000    0.000  176.854  176.854 pipeline_ai.py:406(__exit__)
        1    0.000    0.000  176.853  176.853 threading.py:1115(join)
        1    0.000    0.000  176.853  176.853 threading.py:1153(_wait_for_tstate_lock)
        1    0.000    0.000  176.853  176.853 threading.py:1016(_bootstrap)
        1    0.000    0.000  176.853  176.853 threading.py:1056(_bootstrap_inner)
        1    0.000    0.000  176.853  176.853 threading.py:999(run)
        1    0.000    0.000  176.853  176.853 pipeline_ai.py:395(worker)
        1    0.040    0.040  176.209  176.209 pipeline.py:301(_execute)
        1    0.007    0.007  109.122  109.122 pipeline.py:68(_raw_pages)
        1    0.010    0.010   93.755   93.755 s0_intake.py:628(extract_pages)
        1    0.151    0.151   67.046   67.046 s6_stage.py:1454(run_stage)
       71   14.036    0.198   66.684    0.939 s0_intake.py:480(scan_page_svg)
        2    0.000    0.000   37.665   18.832 pipeline.py:46(save_json)
        2    5.289    2.644   37.664   18.832 __init__.py:120(dump)
        1    0.125    0.125   34.198   34.198 s4_stage.py:335(_plans)
       71    0.006    0.000   32.843    0.463 s0_intake.py:1664(page_owners)
       71    1.771    0.025   32.830    0.462 s0_intake.py:1617(region_owners)
       88    0.001    0.000   32.585    0.370 subprocess.py:1165(communicate)
       88    0.013    0.000   32.584    0.370 subprocess.py:2062(_communicate)
       73    0.001    0.000   31.664    0.434 subprocess.py:506(run)
```

### 関数単独の時間

```text
         428946557 function calls (357293246 primitive calls) in 250.951 seconds

   Ordered by: internal time
   List reduced from 5188 to 30 due to restriction <30>

   ncalls  tottime  percall  cumtime  percall filename:lineno(function)
      970   31.568    0.033   31.568    0.033 {built-in method time.sleep}
  4215654   19.304    0.000   31.050    0.000 s0_intake.py:1628(owner_of)
       27   17.009    0.630   17.009    0.630 decoder.py:343(raw_decode)
66124920/13376210   14.445    0.000   25.293    0.000 encoder.py:334(_iterencode_dict)
       71   14.036    0.198   66.684    0.939 s0_intake.py:480(scan_page_svg)
  1032608   10.020    0.000   23.260    0.000 s0_intake.py:425(_path_points)
106662511    9.612    0.000    9.612    0.000 s0_intake.py:1467(_centre_in)
       27    9.476    0.351    9.476    0.351 encoder.py:205(iterencode)
  1372944    7.673    0.000    7.673    0.000 {method 'findall' of 're.Pattern' objects}
31973670/13374972    7.184    0.000   22.777    0.000 encoder.py:278(_iterencode_list)
    24460    6.032    0.000    6.032    0.000 {method 'feed' of 'xml.etree.ElementTree.XMLParser' objects}
        2    5.289    2.644   37.664   18.832 __init__.py:120(dump)
      212    4.192    0.020    4.192    0.020 core.py:4305(<genexpr>)
27008111/27007812    3.829    0.000    3.836    0.000 {built-in method builtins.isinstance}
  1777/18    3.748    0.002    8.897    0.494 <frozen importlib._bootstrap>:480(_call_with_frames_removed)
   473890    3.723    0.000    3.723    0.000 predicates.py:626(covers)
  1963975    3.649    0.000   17.878    0.000 decorators.py:62(wrapped)
 23875311    3.303    0.000    3.303    0.000 {method 'append' of 'list' objects}
       28    2.645    0.094    4.016    0.143 {method 'read' of '_io.TextIOWrapper' objects}
 13376212    2.538    0.000    4.708    0.000 tempfile.py:636(func_wrapper)
26712798/26710890    2.537    0.000    2.543    0.000 {built-in method builtins.len}
  1371283    2.459    0.000    7.444    0.000 s0_intake.py:399(_matrix)
 13376210    2.375    0.000   27.668    0.000 encoder.py:414(_iterencode)
        1    2.173    2.173  251.020  251.020 run_answers.py:115(_run_one)
 13376211    2.170    0.000    2.170    0.000 {method 'write' of '_io.TextIOWrapper' objects}
 10267345    2.073    0.000    2.073    0.000 {method 'get' of 'dict' objects}
   539300    1.996    0.000    2.055    0.000 creation.py:34(points)
  3461439    1.888    0.000    2.769    0.000 __init__.py:280(_compile)
  8258928    1.879    0.000    1.879    0.000 s0_intake.py:413(_apply)
  1371283    1.834    0.000    3.221    0.000 s0_intake.py:472(_dash_property)
```


## S3

### 累積時間

```text
         505366215 function calls (496177697 primitive calls) in 239.897 seconds

   Ordered by: cumulative time
   List reduced from 5092 to 30 due to restriction <30>

   ncalls  tottime  percall  cumtime  percall filename:lineno(function)
        1    0.000    0.000  239.930  239.930 <frozen runpy>:262(run_path)
        1    0.000    0.000  239.928  239.928 <frozen runpy>:91(_run_module_code)
        1    0.000    0.000  239.928  239.928 <frozen runpy>:65(_run_code)
    874/1    0.022    0.000  239.928  239.928 {built-in method builtins.exec}
        1    0.000    0.000  239.928  239.928 run_answers.py:1(<module>)
        1    0.000    0.000  239.925  239.925 run_answers.py:148(main)
        1    1.817    1.817  239.923  239.923 run_answers.py:115(_run_one)
        1    0.000    0.000  238.074  238.074 pipeline.py:653(run_stage)
    15/12    0.640    0.043  237.957   19.830 profile_stage.py:22(measured)
1551/1548    0.014    0.000  212.013    0.137 {method 'acquire' of '_thread.lock' objects}
        1    0.000    0.000  211.999  211.999 pipeline_ai.py:406(__exit__)
        1    0.000    0.000  211.999  211.999 threading.py:1115(join)
        1    0.000    0.000  211.999  211.999 threading.py:1153(_wait_for_tstate_lock)
        1    0.000    0.000  211.999  211.999 threading.py:1016(_bootstrap)
        1    0.000    0.000  211.999  211.999 threading.py:1056(_bootstrap_inner)
        1    0.000    0.000  211.999  211.999 threading.py:999(run)
        1    0.000    0.000  211.999  211.999 pipeline_ai.py:395(worker)
        1    0.003    0.003  211.278  211.278 pipeline.py:301(_execute)
        1    0.008    0.008  107.891  107.891 pipeline.py:68(_raw_pages)
        1    0.030    0.030  103.370  103.370 s3_stage.py:1329(run_stage)
        1    0.010    0.010   95.048   95.048 s0_intake.py:628(extract_pages)
        1    0.068    0.068   82.377   82.377 s3_stage.py:822(_plan_records)
       71   14.268    0.201   67.499    0.951 s0_intake.py:480(scan_page_svg)
     1248   13.439    0.011   49.586    0.040 s3_stage.py:756(_measured_width)
      202    0.002    0.000   42.357    0.210 subprocess.py:1165(communicate)
      202    0.112    0.001   42.354    0.210 subprocess.py:2062(_communicate)
 39792462   21.483    0.000   33.153    0.000 s2_grid.py:117(_angle)
       71    0.007    0.000   32.583    0.459 s0_intake.py:1664(page_owners)
       71    1.796    0.025   32.570    0.459 s0_intake.py:1617(region_owners)
       73    0.001    0.000   32.094    0.440 subprocess.py:506(run)
```

### 関数単独の時間

```text
         505366215 function calls (496177697 primitive calls) in 239.897 seconds

   Ordered by: internal time
   List reduced from 5092 to 30 due to restriction <30>

   ncalls  tottime  percall  cumtime  percall filename:lineno(function)
      978   31.997    0.033   31.997    0.033 {built-in method time.sleep}
 39792462   21.483    0.000   33.153    0.000 s2_grid.py:117(_angle)
  4215654   19.082    0.000   30.765    0.000 s0_intake.py:1628(owner_of)
       71   14.268    0.201   67.499    0.951 s0_intake.py:480(scan_page_svg)
     1248   13.439    0.011   49.586    0.040 s3_stage.py:756(_measured_width)
     1677   13.119    0.008   13.119    0.008 decoder.py:343(raw_decode)
  1032608   10.109    0.000   23.641    0.000 s0_intake.py:425(_path_points)
106662511    9.596    0.000    9.596    0.000 s0_intake.py:1467(_centre_in)
140989446    9.472    0.000    9.472    0.000 {built-in method builtins.abs}
    44602    9.466    0.000    9.466    0.000 {method 'poll' of 'select.poll' objects}
  1371722    7.835    0.000    7.835    0.000 {method 'findall' of 're.Pattern' objects}
    24460    6.072    0.000    6.072    0.000 {method 'feed' of 'xml.etree.ElementTree.XMLParser' objects}
 23749072    3.270    0.000    3.270    0.000 {method 'append' of 'list' objects}
 14571352    2.993    0.000    3.035    0.000 {built-in method builtins.sorted}
 2381/246    2.906    0.001    2.910    0.012 <frozen abc>:121(__subclasscheck__)
  1777/18    2.629    0.001    6.342    0.352 <frozen importlib._bootstrap>:480(_call_with_frames_removed)
11192367/3642425    2.556    0.000    4.761    0.000 encoder.py:334(_iterencode_dict)
  1371283    2.460    0.000    7.489    0.000 s0_intake.py:399(_matrix)
      238    2.324    0.010    4.969    0.021 s3_lists.py:64(_rails)
24730451/24728455    2.320    0.000    2.320    0.000 {built-in method builtins.len}
     2166    2.018    0.001    2.636    0.001 {method 'read' of '_io.TextIOWrapper' objects}
  9573831    1.989    0.000    1.989    0.000 {method 'get' of 'dict' objects}
  8258928    1.965    0.000    1.965    0.000 s0_intake.py:413(_apply)
  9417983    1.956    0.000    2.272    0.000 {built-in method builtins.min}
  3506032    1.923    0.000    2.791    0.000 __init__.py:280(_compile)
  1371283    1.833    0.000    3.224    0.000 s0_intake.py:472(_dash_property)
        1    1.817    1.817  239.923  239.923 run_answers.py:115(_run_one)
       71    1.796    0.025   32.570    0.459 s0_intake.py:1617(region_owners)
10753961/10753662    1.779    0.000    4.690    0.000 {built-in method builtins.isinstance}
  8907136    1.732    0.000    1.885    0.000 {built-in method builtins.max}
```


## S1

### 累積時間

```text
         330756369 function calls (323141937 primitive calls) in 221.958 seconds

   Ordered by: cumulative time
   List reduced from 5140 to 30 due to restriction <30>

   ncalls  tottime  percall  cumtime  percall filename:lineno(function)
        1    0.000    0.000  223.378  223.378 <frozen runpy>:262(run_path)
        1    0.000    0.000  223.376  223.376 <frozen runpy>:91(_run_module_code)
        1    0.000    0.000  223.376  223.376 <frozen runpy>:65(_run_code)
    874/1    0.022    0.000  223.376  223.376 {built-in method builtins.exec}
        1    0.000    0.000  223.376  223.376 run_answers.py:1(<module>)
        1    0.000    0.000  223.373  223.373 run_answers.py:148(main)
        1    0.869    0.869  223.371  223.371 run_answers.py:115(_run_one)
        1    0.000    0.000  222.410  222.410 pipeline.py:653(run_stage)
     12/8    0.000    0.000  222.369   27.796 profile_stage.py:22(measured)
1207/1204    0.005    0.000  210.047    0.174 {method 'acquire' of '_thread.lock' objects}
        1    0.000    0.000  210.042  210.042 pipeline_ai.py:406(__exit__)
        1    0.000    0.000  210.042  210.042 threading.py:1115(join)
        1    0.000    0.000  210.042  210.042 threading.py:1153(_wait_for_tstate_lock)
        1    0.000    0.000  210.042  210.042 threading.py:1016(_bootstrap)
        1    0.000    0.000  210.042  210.042 threading.py:1056(_bootstrap_inner)
        1    0.000    0.000  210.042  210.042 threading.py:999(run)
        1    0.000    0.000  210.042  210.042 pipeline_ai.py:395(worker)
        1    0.683    0.683  210.034  210.034 pipeline.py:301(_execute)
        1    0.008    0.008  106.114  106.114 pipeline.py:68(_raw_pages)
        1    0.012    0.012   99.450   99.450 s0_intake.py:628(extract_pages)
        1    0.015    0.015   93.041   93.041 s1_page_roles.py:2231(run_pages)
       56    0.012    0.000   78.007    1.393 s1_page_roles.py:1860(split_figures)
       54    0.100    0.002   77.953    1.444 s1_page_roles.py:1656(untitled_check)
      473    7.090    0.015   77.840    0.165 s1_page_roles.py:1627(_touches)
       71   14.904    0.210   71.954    1.013 s0_intake.py:480(scan_page_svg)
 15950966   10.907    0.000   67.471    0.000 s1_page_roles.py:1630(near)
16058532/16058464    3.802    0.000   56.846    0.000 {built-in method builtins.any}
 15967315   33.807    0.000   52.836    0.000 s1_page_roles.py:1632(<genexpr>)
       99    0.001    0.000   43.794    0.442 subprocess.py:1165(communicate)
       99    0.020    0.000   43.792    0.442 subprocess.py:2062(_communicate)
```

### 関数単独の時間

```text
         330756369 function calls (323141937 primitive calls) in 221.958 seconds

   Ordered by: internal time
   List reduced from 5140 to 30 due to restriction <30>

   ncalls  tottime  percall  cumtime  percall filename:lineno(function)
     1096   37.650    0.034   37.650    0.034 {built-in method time.sleep}
 15967315   33.807    0.000   52.836    0.000 s1_page_roles.py:1632(<genexpr>)
153841858   21.260    0.000   21.260    0.000 {method 'get' of 'dict' objects}
       71   14.904    0.210   71.954    1.013 s0_intake.py:480(scan_page_svg)
  1032608   12.451    0.000   26.220    0.000 s0_intake.py:425(_path_points)
 15950966   10.907    0.000   67.471    0.000 s1_page_roles.py:1630(near)
  1371456    7.938    0.000    7.938    0.000 {method 'findall' of 're.Pattern' objects}
      473    7.090    0.015   77.840    0.165 s1_page_roles.py:1627(_touches)
    24461    6.496    0.000    6.496    0.000 {method 'feed' of 'xml.etree.ElementTree.XMLParser' objects}
       96    6.403    0.067    6.403    0.067 decoder.py:343(raw_decode)
     7796    5.943    0.001    5.943    0.001 {method 'poll' of 'select.poll' objects}
      114    3.911    0.034    3.911    0.034 {method 'encode' of 'ImagingEncoder' objects}
16058532/16058464    3.802    0.000   56.846    0.000 {built-in method builtins.any}
 21137787    3.132    0.000    3.132    0.000 {method 'append' of 'list' objects}
      946    2.865    0.003    2.866    0.003 s1_page_roles.py:1618(_endpoints)
  1371283    2.567    0.000    7.750    0.000 s0_intake.py:399(_matrix)
20685203/20683329    2.106    0.000    2.107    0.000 {built-in method builtins.len}
  1371283    1.949    0.000    3.432    0.000 s0_intake.py:472(_dash_property)
  3450003    1.944    0.000    2.869    0.000 __init__.py:280(_compile)
  8258928    1.930    0.000    1.930    0.000 s0_intake.py:413(_apply)
8740984/8740685    1.666    0.000    1.674    0.000 {built-in method builtins.isinstance}
  2767167    1.556    0.000    2.552    0.000 ElementTree.py:1302(read_events)
6916301/1385846    1.414    0.000    3.117    0.000 encoder.py:334(_iterencode_dict)
 2335/244    1.208    0.001    1.212    0.005 <frozen abc>:121(__subclasscheck__)
3416460/1382950    1.130    0.000    2.431    0.000 encoder.py:278(_iterencode_list)
   693332    1.053    0.000    1.053    0.000 {method 'split' of 're.Pattern' objects}
       16    0.930    0.058    0.930    0.058 {method 'resize' of 'ImagingCore' objects}
  1042098    0.906    0.000    0.906    0.000 {built-in method builtins.round}
  3242644    0.901    0.000    0.901    0.000 {method 'rsplit' of 'str' objects}
        1    0.869    0.869  223.371  223.371 run_answers.py:115(_run_one)
```

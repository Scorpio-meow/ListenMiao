export const FPS = 25;

export const MEETING = {
  seconds: 22,
  levels: "001001ipsqhcouqsgcjyzwtwomhcnp6bpolbghrhhheefieddb98abaa87510000001111111tzt6rxqusrtolunlzvsuicvm7xtpdrlqjbatpspqlc11100bozwb46alhlla8lmkgbcqgdf91110000000000000000cklkkhgg80goj5mupwwrodimhj93jicb837eiiiie9hfibdje5fhe23b7100111111111136voietc7urn3erpqrpttcartsuqjb7jjj7jjaeemh9411111110000000002018cxwrplg6ouohedfgg99agjjiiic4mpkbb9hfedgdgjkh9498ffed9300eknk46aba389hf47gmlgeb458akke5bc5ihaada510100001111111110259kxmg9630010003zzu4euoqlkwvxxrojih1cglpi5pplkignomdnlkgakibic6fhqrljknga11111000000000028ed9hl6kpf72117chc8kjhhd6hg38nieb97bfcc8d82000000",
  runs: {
    plain: [
      [0.0, 2.6, 1, "我們先確認這週的上線時程"],
      [2.6, 4.76, 2, "API 文件昨天更新了"],
      [4.76, 6.48, 2, "熱詞也加好了"],
      [6.48, 9.32, 1, "那 Docker 印象檔就下週發佈"],
      [9.32, 11.76, 2, "測試報告我週五前補上"],
      [11.76, 14.12, 1, "字幕檔我先匯出 SRT"],
      [14.12, 16.36, 1, "為了逐字稿下午給大家"],
      [16.36, 19.96, 2, "好 openvino 的版本我也一起確認"],
      [19.96, 22.0, 1, "那就這樣下週一再對一次進度"],
    ],
    punct: [
      [0.0, 2.6, 1, "我們先確認這週的上線時程"],
      [2.6, 4.76, 2, "API 文件，昨天更新了，"],
      [4.76, 6.48, 2, "熱詞也加好了。"],
      [6.48, 9.32, 1, "那 Docker 印象檔就下週發佈"],
      [9.32, 11.76, 2, "測試報告我週五前補上"],
      [11.76, 14.12, 1, "字幕檔，我先匯出 SRT"],
      [14.12, 16.36, 1, "為了逐字稿，下午給大家"],
      [16.36, 19.96, 2, "好 openvino 的版本，我也一起確認，"],
      [19.96, 22.0, 1, "那就這樣下週一再對一次進度。"],
    ],
    hot: [
      [0.0, 2.6, 1, "我們先確認這週的上線時程"],
      [2.6, 4.76, 2, "API 文件昨天更新了"],
      [4.76, 6.48, 2, "熱詞也加好了"],
      [6.48, 9.32, 1, "那 Docker 映像檔就下週發佈"],
      [9.32, 11.76, 2, "測試報告我週五前補上"],
      [11.76, 16.4, 1, "字幕檔我先匯出 SRT Word 逐字稿下午給大家"],
      [16.4, 20.0, 2, "好 OpenVINO 的版本我也一起確認"],
      [20.0, 22.0, 1, "那就這樣 下週一再對一次進度"],
    ],
    hotPunct: [
      [0.0, 2.6, 1, "我們先確認這週的上線時程"],
      [2.6, 4.76, 2, "API 文件，昨天更新了，"],
      [4.76, 6.48, 2, "熱詞也加好了。"],
      [6.48, 9.32, 1, "那 Docker 映像檔就下週發佈"],
      [9.32, 11.76, 2, "測試報告我週五前補上"],
      [11.76, 16.4, 1, "字幕檔，我先匯出 SRT Word 逐字稿，下午給大家"],
      [16.4, 20.0, 2, "好 OpenVINO 的版本，我也一起確認，"],
      [20.0, 22.0, 1, "那就這樣 下週一再對一次進度。"],
    ],
  },
};

export const TAIGI_LEVELS = {
  "52596": "00000003cmmn9dxwxwwxlffnh3113kponoosxvk7319pljgmmppzolc48lo8mkfa85221110000",
  "52503": "00000004ctqfjrk824he5gqqod215lrq8aszyjhfsk37grpsi78sxutrqmkje83100",
  "55545": "000000001epme7dg9cmzwttuvk510fporlc5ghfhg8hfzstoib72110000001368dpyvi44nolki621hqtpojjjjjijmqqsh52110fstniicee7345cif7531100000000000",
};

export const SONGS = [
  {
    title: "望春風",
    credit: "鄧雨賢 曲",
    tempo: 76,
    opening: 8,
    roots: "1 6 1 5 | 1 2 5 1 | 2 6 6 5 | 1 6 5 1",
    score: `5,. 5,_ 6, 1 | 2 1_ 2_ 3 - | 5. 3_ 3_ 2_ 1 | 2 - - -
      | 3. 5_ 5 3_ 5_ | 1. 2_ 2 - | 5,. 3_ 3 2 | 1 - - -
      | 2. 2_ 3 2_ 1_ | 6, 5,_ 6,_ 1 - | 6,. 1_ 2 3 | 5 - - -
      | 5. 5_ 6 5_ 3_ | 3 2_ 1_ 6, - | 5,. 3_ 3 2 | 1 - - -`,
  },
  {
    title: "雨夜花",
    credit: "鄧雨賢 曲",
    tempo: 82,
    opening: 9,
    roots: "1 1 1 5 5 | 1 6 1 1 1",
    score: `5,_ 6,_ 5, 3 | 3_ 2_ 1_ 6,_ 5, | 1_ 2_ 3 5_ 1= 2= | 3_ 3_ 2 - | - - -
      | 5_ 5_ 5_ 3= 5= 3 | 3_ 2= 3= 2_ 1_ 6, | 5,_ 6,_ 5, 3 | 3_ 2_ 1 - | - - -`,
  },
  {
    title: "丟丟銅仔",
    credit: "宜蘭民謠",
    tempo: 118,
    opening: 6,
    roots: "2 2 2 2 5 5 | 6 6 2 6 5 6 2 5",
    score: `2 3 | 2_ 3_ 2_ 1_ | 2_ 3_ 2_ 1_ | 2 1_ 6,_ | 5, 6,_ 1_ | 5, -
      | 6, 2 | 6,_ 1_ 1_ 6,_ | 2 2 | 6,_ 1_ 1_ 6,_ | 5,_ 5,_ 5,_ 5,_ | 6,_ 1_ 6,_ 5,_ | 2, 6, | 5, -`,
  },
];

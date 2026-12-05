# 鏈嶅姟鍣ㄨ縼绉昏褰曪細74.121.190.50 鈫?189.24.105.217

鏃ユ湡锛?026-12-04
鎵ц锛欴eepSeek Harness 杩愮淮瀛愪唬鐞?
## 1. 鐩爣涓庤寖鍥?
鎶婃棫杩愯惀鏈哄叏閮ㄤ笟鍔¤縼绉诲埌鏂版満锛堝潎涓?Ubuntu 24.04 + 瀹濆闈㈡澘 13.2.0锛夛細

- PHP 绔欑偣锛歚/www/wwwroot/*` 涓?`/www/dk_project/wwwroot/*`锛坣ginx root 鎸囧悜鍚庤€咃級
- MySQL 5.7锛氭暟鎹簱 `pay_317ak_com`锛?8 寮犺〃锛? 绔欑偣鐢ㄦ埛
- 搴旂敤鏁版嵁锛歚/www/dk_project`锛?6G锛屽惈 chatgpt2api data 7.2G / pgdata 464M / newapi 5.7G 绛夛級
- Docker锛? 濂?compose 缂栨帓 + 鑷畾涔夐暅鍍?- nginx锛? 涓珯鐐?vhost + 璇佷功 + 鍙嶄唬閰嶇疆
- 瀹濆璁″垝浠诲姟锛歳oot crontab 4 鏉?+ `/www/server/cron` 鑴氭湰 + 闈㈡澘 `crontab.db` 璁板綍
- 澶囦唤涓庢棩蹇楋細`/www/backup` 7.9G銆乣/www/wwwlogs`
- 鍏朵粬锛歚/root`锛?66M锛屽惈 qm 鏇存柊浠ｇ悊锛夈€乣/etc/cron.d/qm-update-agent`

## 2. 杩佺Щ鍓嶇幆澧?
| 椤?| 鏃ф満 74.121.190.50 | 鏂版満 189.24.105.217 |
|---|---|---|
| 绯荤粺 | Ubuntu 24.04.5, 32c/125G/1.8T | Ubuntu 24.04.1, 16c/31G/320G |
| 瀹濆 | 13.2.0锛堥潰鏉?8888锛?| 13.2.0锛堥潰鏉?38799锛?|
| nginx | 1.30.6锛堝疂濉旂紪璇戯級 | 杩佺Щ鏃т簩杩涘埗/閰嶇疆 |
| PHP | 8.1锛坄/www/server/php/81`锛宻ocket `/tmp/php-cgi-81.sock`锛?| 杩佺Щ鍚岀増鏈?|
| MySQL | 5.7.44锛宒atadir `/www/server/data`锛宺oot 瀵嗙爜 admin | 5.7.44锛坮oot 瀵嗙爜閲嶇疆涓?admin锛?|
| Docker | 29.9.3 / compose v5.7.0 | 瀹夎 docker.io 29.1.3 / compose 2.40.3 |

杩愯瀹瑰櫒锛歚qingmeng-gpt(3100)`銆乣qingmeng-postgres`銆乣qingmeng-gpt-pool(9999)`銆乣flaresolverr(8191)`銆乣custom(30001)`銆乣newapi_zff3-new-api-1(3000)`銆乣newapi_zff3-mysql-1(127.0.0.1:3307)`銆乣newapi_zff3-redis-1`

## 3. 鎵ц姝ラ

1. 鏂版満瀹夎 Docker + compose 鎻掍欢锛宍systemctl enable --now docker`
2. 鏃ф満鐢熸垚 root ed25519 瀵嗛挜 鈫?鍐欏叆鏂版満 `authorized_keys`锛屾柊鏈哄紑鍚?`PubkeyAuthentication`
3. 棰勫悓姝ワ紙鏃ф満鍦ㄧ嚎锛夛細`/www/dk_project`銆乣/www/wwwroot`銆乣/www/server/panel/vhost`銆乣/www/server/cron`銆乣/www/server/panel/data/compose`銆乣/www/server/php/81`銆乣/www/server/nginx`銆乣/etc/init.d/{nginx,php-fpm-81}`銆乣/etc/my.cnf`銆侀潰鏉?`data/db`銆乣/www/backup`銆乣/www/wwwlogs`銆乣/root`
4. 闀滃儚锛歚docker save` 3 涓嚜瀹氫箟闀滃儚锛坬ingmeng-gpt:1.1.7.2銆乹ingmeng-gpt-pool:latest銆乧hatgpt2api-custom:latest锛夆啋 747M 鈫?鏂版満 `docker load`锛涘叕鍏遍暅鍍忔柊鏈虹洿鎺?pull
5. MySQL锛氭棫鏈?`mysqldump pay_317ak_com`锛?60K gz锛夆啋 鏂版満瀵煎叆锛涚敤鏃?mysql.user 涓殑 `authentication_string` 閲嶅缓绔欑偣鐢ㄦ埛
6. 鏂版満闈㈡澘锛氬仠 bt 鈫?瑕嗙洊 `site.db/database.db/crontab.db/docker.db`锛堝師鏂囦欢澶囦唤涓?`*.new-host-backup`锛夆啋 鍚?bt
7. 鏂版満鍚姩 `php-fpm-81`锛涙棫 nginx 浜岃繘鍒?閰嶇疆灏变綅鍚?`nginx -t` 閫氳繃骞堕噸鍚?8. root crontab 杩佺Щ涓烘棫鏈?4 鏉★紱`/etc/cron.d/qm-update-agent` 杩佺Щ
9. `docker network create baota_net`锛坣ewapi 缂栨帓渚濊禆锛夛紝4 濂?compose `up -d --force-recreate`

## 4. 楠岃瘉缁撴灉锛堟柊鏈猴紝鍏ㄩ儴閫氳繃锛?
| 妫€鏌ラ」 | 缁撴灉 |
|---|---|
| `/version` | `1.9.43` |
| 瀹瑰櫒 | 8 涓叏閮?`Up`/healthy |
| 璐﹀彿姹?| `total=8352, usable=8352, invalid=0` |
| 鍥剧墖鐢熸垚 smoke | `POST /v1/images/generations` 鈫?200锛?.06MB PNG锛?8.9s |
| PHP 绔欑偣 | `pay.ffxthvxfrfhj.vip` 鈫?200锛?8KB 姝ｅ父娓叉煋锛?|
| MySQL 琛屾暟瀵规瘮 | `card_code=0 / auth_info=1 / config=98`锛屾柊鏃т竴鑷?|
| 鍙嶄唬绔欑偣锛圚ost 澶达級 | hao鈫?00銆乤iapi鈫?00銆乧hat鈫?02銆乫ree鈫?04锛堜笌鏃ф満涓€鑷达級 |
| 鍩熷悕+SSL锛坄curl --resolve`锛?| 5 涓煙鍚嶅潎杩斿洖涓庡師鏈虹浉鍚岀殑鐘舵€佺爜 |
| 璁″垝浠诲姟 | cron 鑴氭湰 13:49 鎵ц鎴愬姛锛坧ay cron.php锛?|
| 寮€鏈鸿嚜鍚?| nginx/mysqld/bt/docker/php-fpm-81 鍏ㄩ儴 enabled+active |
| 鏁版嵁浣撶Н | dk_project 16G銆亀wwroot 1.7G銆乥ackup 7.9G |

## 5. 鍒囨崲姝ラ锛堝緟鎵ц锛屽仠鏈虹害 3鈥? 鍒嗛挓锛?
鏂版満鑴氭湰锛?- `/root/cutover_apply.sh`锛氬仠瀹瑰櫒 鈫?閲嶅缓 pay 搴撳鍏ユ渶缁?dump 鈫?**閲嶅缓 qingmeng 搴撳苟 pg_restore 鏈€缁?dump** 鈫?閲嶅惎 php/nginx 鈫?4 濂?compose up 鈫?闈㈡澘瀹瑰櫒鏄犲皠淇 鈫?鍏ㄩ潰鑷

鏃ф満鑴氭湰锛?- `/root/cutover_freeze.sh`锛氬浠藉苟娓呯┖ crontab 鈫?鍋?nginx 鈫?**pg_dump qingmeng锛堜竴鑷村揩鐓э級** 鈫?鍋滃叏閮ㄥ鍣?鈫?鍋?bt 鈫?瀵煎嚭鏈€缁?`paydb-final.sql.gz` 鈫?`rsync --delete` 鏈€缁堝閲?鈫?鎺ㄩ€佷袱涓暟鎹簱 dump
- `/root/rollback_old.sh`锛氭仮澶?crontab 鈫?鍚?nginx/bt 鈫?4 濂?compose up锛堝洖婊氱敤锛?
### 浜嬫晠涓庝慨澶嶏紙2026-12-04 22:10 閲嶅惎婕旂粌鍙戠幇锛?
閲嶅惎婕旂粌鍚?`qingmeng-gpt` 鍚姩鍗″湪 `INSERT INTO storage_revisions` 涓嶈繑鍥烇紙pg 鍚庣 sleeping/active銆佹棤閿佺瓑寰咃級锛岃鏄?*鐢?rsync 鍦ㄧ嚎鎷疯礉鐨?postgres 鏁版嵁鐩綍瀛樺湪闅愭€т笉涓€鑷?*銆傚缃細
- 鏃ф満 `pg_dump -Fc qingmeng`锛?1MB gz锛夆啋 鏂版満 `drop database / create database / pg_restore`
- 鎭㈠鍚?app 绔嬪嵆 healthy锛宍/version`銆?,352 璐﹀彿銆佸浘鐗囩敓鎴?200 OK 鍏ㄩ儴姝ｅ父
- 鍥犳鍒囨崲鏂规鏀逛负锛?*PostgreSQL 鐢?pg_dump/pg_restore锛堝純鐢?pgdata 鐩存帴鎷疯礉锛?*锛孧ySQL 鐢?mysqldump/瀵煎叆锛沗/www/dk_project` 鍏朵綑鏁版嵁浠嶇敤 rsync

### 鍒囨崲鑴氭湰婕旂粌锛? 娆★紝鏈€缁堝叏閮ㄩ€氳繃锛?
婕旂粌鏆撮湶骞朵慨澶嶇殑涓や釜鐪熷疄闂锛?
1. **椤哄簭閿欒**锛氬厛 `docker compose down`锛堝垹闄?postgres 瀹瑰櫒锛夊悗鍐?`docker start qingmeng-postgres` 鈫?鎶?No such container锛孌B 鏈仮澶嶃€?   淇锛歞own 鍚庡厛 `docker compose up -d postgres` 骞剁瓑 `pg_isready`锛屽啀 drop/create/pg_restore锛屾渶鍚?`up -d --force-recreate` 鍏ㄩ儴鏈嶅姟銆?2. **nginx 浠ｇ悊缂撳瓨鐩綍鏉冮檺**锛氳縼绉昏繃鏉ョ殑 `/www/server/nginx/proxy_cache_dir` 鏉冮檺涓嶅尮閰嶏紝nginx worker 鎶?`opendir() Permission denied`锛屽弽浠ｇ珯鐬椂 500銆?   淇锛歛pply 鑴氭湰鍦?nginx 閲嶅惎鍓嶆墽琛?`chown -R www:www` + `chmod 700`锛堝惈 `/www/dk_project/sites/*/proxy_cache_dir`锛夈€?
鑴氭湰鍚屾椂澧炲姞浜?*棰勬**锛坉ump 鏂囦欢缂哄け/涓虹┖鍗充腑姝級銆?*鍏抽敭缁撴灉鏍￠獙**锛坄mysql_tables>=30`銆乣pg_accounts>=1000`銆乣app_ready`锛夛紝澶辫触鍗虫姤閿欓€€鍑猴紝閬垮厤甯︾梾鍒囨崲銆?
绗笁娆″畬鏁存紨缁冪粨鏋滐紙涓庢寮忓垏鎹㈡祦绋嬩竴鑷达級锛?```
preflight_ok pay=260K pg=31M
down 脳4 鈫?MySQL tables=38 鈫?pg_up 鈫?pg_ready 鈫?pg_restore_errors=0
pg_accounts=8352 鈫?php81/nginx active 鈫?up 脳4 鈫?app_ready=1
version=1.9.43  acc=8352  free=404 chat=302 hao=200 aiapi=200 pay=200
```



## 6. 鍒囨崲缁撴灉锛?026-12-04 23:0x 宸茬敓鏁堬級

鐢ㄦ埛宸插皢鍏ㄩ儴鍩熷悕瑙ｆ瀽鍒囨崲鍒版柊鏈?`189.24.105.217`锛屽叕缃戦獙璇侀€氳繃锛?
| 鍩熷悕 | 缁撴灉 |
|---|---|
| free.317ak.cc | `/version` 鈫?`{"version":"1.9.43"}`锛沗/api/accounts/credential-summary` 鈫?`total=8352` |
| chat.317ak.cc | 302锛堣烦鐧诲綍椤碉紝涓庡師鏈轰竴鑷达級 |
| hao.317ak.cc | 200锛坈ustom 搴旂敤 v3.2.3锛?|
| aiapi.qmg2s.com | 200 |
| pay.ffxthvxfrfhj.vip | 200锛圥HP 8.1 + MySQL 姝ｅ父锛?|

鍒囨崲鍚庝笟鍔＄姸鎬侊細`version=1.9.43`銆佽处鍙?8,352銆乤dmission p95 2.0ms銆乵onitor success_rate 100%銆佸綋鏃ユ垚鍔?1,881 / 澶辫触 5锛? 涓鍣ㄥ叏閮?healthy銆?
### PHP 鎵╁睍 / 绂佺敤鍑芥暟杩佺Щ锛堢敤鎴烽噸鐐硅姹傦級

- 鏁寸洰褰曡縼绉?`/www/server/php/81`锛堝惈 `lib/php/extensions/no-debug-non-zts-20210902/` 涓嬬殑
  `ixed.8.1.lin`锛圫ourceGuardian锛岀敤鎴疯嚜琛屼笂浼狅級銆乣opcache.so`銆乣zip.so`锛?- `php.ini` 涓?`php-cli.ini` 鍧囬殢鐩綍杩佺Щ锛歚extension = zip.so`銆乣extension=ixed.8.1.lin`銆?  瀹屾暣 `disable_functions` 鍚嶅崟銆乣max_execution_time=300`銆乣memory_limit=128M`銆佷笂浼?50M
- 闈㈡澘鍏冩暟鎹細`/www/server/panel/config/php_versions.json`銆乣data/php81_md5.pl`銆?  `data/php-fpm81_md5.pl`銆乣data/phplib.conf`銆乣data/phplib.json`銆乣phpmyadmin/version.pl` 宸插悓姝?- 楠岃瘉 `php -m`锛氫笌鏃ф満**瀹屽叏涓€鑷?*锛堝惈 SourceGuardian銆乬d銆乮ntl銆亃ip銆乻odium 绛夛級
- 闈㈡澘 `php_info.php` 杈撳嚭锛歚SourceGuardian: true`锛堥潰鏉?PHP 8.1 鈫?鎵╁睍绠＄悊椤靛彲瑙?宸插畨瑁?锛?- `php-fpm-81` 鏈嶅姟 active + 寮€鏈鸿嚜鍚紱绔欑偣 `enable-php-81.conf` 鎸囧悜 `/tmp/php-cgi-81.sock` 姝ｅ父

### 甯﹀瀹炴祴锛?026-12-04 23:0x锛屾柊鏈?Frankfurt / AS979 NetLab Global锛?
| 娴嬭瘯 | 涓嬭浇 | 涓婁紶 |
|---|---|---|
| Ookla #44477 TELE AG Frankfurt | 980.80 Mbps | 44.45 Mbps |
| Ookla #50771 GSL Networks Frankfurt | 964.25 Mbps | 36.26 Mbps |
| Ookla #54577 WEMACOM Frankfurt | 891.74 Mbps | 34.04 Mbps |
| speedtest-cli锛堣嚜鍔ㄥ氨杩戯級 | 542.98 Mbps | 12.15 Mbps |
| Cloudflare 鍗曟祦 / 4 璺苟鍙戣仛鍚?| 鈥?| 18 Mbps / **36.6 Mbps** |
| iperf3 鏂版満鈫掓棫鏈猴紙缇庤タ锛? 娴侊級 | 鈥?| 1.14鈥?.57 Mbps锛堣法澧冿級 |
| iperf3 鏃ф満鈫掓柊鏈猴紙缇庤タ鈫掓柊鏈猴級 | 587 Mbps | 鈥?|

缁撹锛?*涓嬭 鈮?0.9鈥?.98 Gbps锛堣揪鍒板崈鍏嗭級**锛?*涓婅浠?鈮?35鈥?5 Mbps**锛堝洓璺苟鍙戣仛鍚堜篃鍙湁 36.6 Mbps锛?璇存槑鏄摼璺?绔彛绾т笂琛岄檺閫燂紝涓嶆槸鍗曠珯闄愰€燂級锛屼笌鏈嶅姟鍟?涓婁笅鍗冨厗瀵圭瓑"鐨勮娉曚笉绗︺€傝法澧冨埌缇庤タ涓婅鏇翠綆
锛?.5 Mbps 绾э級锛屼笅琛?587 Mbps銆傝嫢涓氬姟闇€瑕佸ぇ涓婅锛堜緥濡傛妸澶у浘 b64 缁撴灉鍥炰紶鐢ㄦ埛锛夛紝闇€鍚戞湇鍔″晢纭鏄惁
涓?1G 涓嬭 / 40M 涓婅 鐨勯潪瀵圭О绔彛锛屾垨鐢宠涓婅皟涓婅銆?


鐩磋繛 A 璁板綍锛堟敼涓?189.24.105.217锛夛細

- `free.317ak.cc`锛?4.121.190.50 鈫?189.24.105.217
- `aiapi.qmg2s.com`锛?4.121.190.50 鈫?189.24.105.217

CDN 鍥炴簮锛坄cnmnmsl.top` 灞傦紝鍥炴簮 IP 鈫?189.24.105.217锛夛細

- `chat.317ak.cc`锛圕NAME 鈫?cnmnmsl.top锛?- `hao.317ak.cc`锛圕NAME 鈫?cnmnmsl.top锛?- `pay.ffxthvxfrfhj.vip`锛圕NAME 鈫?t83dquet.cnmnmsl.top锛屽嚭鍙?95.82.9.1锛?
## 7. 鍥炴粴

鏃ф満淇濈暀瀹屾暣鏁版嵁涓庨暅鍍忋€佸鍣ㄥ凡灏变綅銆傝嫢闇€鍥炴粴锛欴NS/CDN 鏀瑰洖 74.121.190.50锛屾棫鏈烘墽琛?`/root/rollback_old.sh` 鍗虫仮澶嶆湇鍔°€?
## 8. 澶囨敞

- 鏂版満瀹濆闈㈡澘绔彛浠嶄负 38799锛堟棫鏈?8888锛夛紝闈㈡澘璐﹀彿涓哄畨瑁呮椂璁剧疆鐨?3121871622
- 鏂版満 MySQL root 瀵嗙爜宸查噸缃负 `admin`锛屼笌闈㈡澘 `mysql_root` 璁板綍涓€鑷?- 鏃ф満 `/var/lib/docker`锛?.3G 鍘嗗彶闀滃儚灞傦級鏈縼绉伙紝浠呰縼绉讳笟鍔℃墍闇€闀滃儚
- 杩佺Щ鍚庨渶鎶婂贰妫€鎻愰啋鎸囧悜鏂版満 IP/鍩熷悕


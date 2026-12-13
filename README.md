# ReMatching Remesh pour Houdini

Un SOP Houdini, **ReMatching Remesh**, qui remaille une surface triangulée
pour obtenir un nombre de points choisi. Il utilise l'algorithme de l'article :

> F. Maggioli, D. Baieri, E. Rodolà, S. Melzi,
> *ReMatching: Low-Resolution Representations for Scalable Shape Correspondence*,
> [arXiv:2305.09274](https://arxiv.org/abs/2305.09274).
> Implémentation de référence en C++ : [filthynobleman/rematching](https://github.com/filthynobleman/rematching).

Ce dépôt est le portage pour Houdini du plugin Blender
[filthynobleman/rematching-blender-plugin](https://github.com/filthynobleman/rematching-blender-plugin).
Il reprend tel quel le **moteur** de ce plugin, sous licence MIT : un cœur
C++17 sans dépendance et une version Python/NumPy de secours, qui donnent des
résultats identiques au bit près. Il expose les mêmes réglages. Pour une même
entrée et les mêmes réglages, il produit **les mêmes points et les mêmes
triangles orientés** que le plugin Blender et que le programme `Remesh` de
l'implémentation de référence. La partie propre à Houdini est l'intégration :
l'asset, le cook, le cache, le transfert d'attributs et l'étagère.

**Statut : version 0.1.0, pas encore essayée dans Houdini.** Le moteur et la
logique du SOP sont testés hors de Houdini (voir [Tests](#tests)). En revanche,
la création de l'asset et les appels à l'API `hou` n'ont pas encore été lancés
dans un vrai Houdini.

---

## Ce que fait l'algorithme

Le moteur suit les mêmes étapes que l'application `Remesh` de référence. Les
noms entre parenthèses sont ceux des fichiers C++ d'origine.

1. **Réparation des non-variétés** (`clean.cpp`, `MakeManifold`). Quand une
   arête est partagée par plus de deux triangles, seuls les deux plus grands
   sont gardés. Quand les triangles autour d'un sommet forment plusieurs
   éventails, le sommet est dédoublé.
2. **Rééchantillonnage**, optionnel (`preprocess.cpp`). Les arêtes plus
   longues que `2·√(A / (4·N·√3))` sont coupées en leur milieu, où A est
   l'aire totale et N le nombre de points visé. On recommence jusqu'à 64 fois.
   Le maillage devient ainsi plus régulier avant l'échantillonnage.
3. **Échantillonnage du point le plus éloigné sur un Voronoï géodésique**
   (`graph.cpp`, `voronoifps.cpp`). L'algorithme choisit un premier sommet
   selon la graine. Il ajoute ensuite, un par un, le sommet le plus éloigné de
   tous ceux déjà choisis, jusqu'au nombre visé. Les distances sont calculées
   par l'algorithme de Dijkstra sur le graphe des arêtes. Chaque sommet est
   rattaché à la cellule de Voronoï de l'échantillon le plus proche. Le poids
   d'une arête dépend du réglage *Isophotic Weight* (t) :
   - t = 0 : longueur de l'arête, comme dans l'implémentation de référence ;
   - 0 < t < 1 : `(1 − t)·L/L̄ + t·angle`, où L̄ est la longueur moyenne des
     arêtes et *angle* l'angle entre les normales des deux extrémités
     (métrique isophotique) ;
   - t = 1 : l'angle seul, la longueur ne servant qu'à départager les égalités.
4. **Raffinement « flat-union »** (`flatunion.cpp`, `regiondict.cpp`). Tant
   que les cellules ne forment pas un maillage dual valide (par exemple deux
   cellules voisines par plusieurs bords disjoints), des échantillons sont
   ajoutés là où ça coince. Ce raffinement s'arrête au plus tard après
   *Max Flat-Union Iterations* passes (200 par défaut). C'est pourquoi le
   résultat peut compter un peu plus de points que demandé.
5. **Reconstruction** (`reconstruction.cpp`). Chaque échantillon devient un
   point du résultat. Chaque triangle d'entrée dont les trois sommets tombent
   dans trois cellules différentes donne un triangle de sortie, avec
   l'orientation du triangle d'entrée. Les doublons sont éliminés.
6. **Nettoyage** (`clean.cpp`, `CleanUp`). Les points plus proches que 10⁻⁴
   fois la diagonale de la boîte englobante sont fusionnés. Les non-variétés
   sont réparées une seconde fois. Si *Remove Small Parts* est activé, les
   morceaux de moins de 1 % de l'aire totale ou de 3 triangles au plus sont
   supprimés. Si tous les morceaux devaient disparaître, le plus grand est gardé.

En plus du maillage, le moteur renvoie le lien entre la sortie et l'entrée :

- **une recette par point de sortie** : jusqu'à 3 points d'entrée et leurs
  poids barycentriques ;
- **le triangle source de chaque triangle de sortie**, avec la correspondance
  coin à coin.

C'est ce lien qui permet à l'intégration Houdini de reconstruire la sortie à
partir de l'entrée vivante.

---

## Le SOP dans Houdini

### Réseau interne de l'asset

```
entrée ─► convert (en polygones)
       ─► wrangle : ne garder que les polygones fermés
       ─► divide : triangulation
       ─► wrangle : noter les 3 points de chaque triangle (__rm_a/b/c)
       ─► Python SOP : remaillage, cache, transfert d'attributs
       ─► sortie
```

Les courbes, les polygones ouverts, les primitives empaquetées et les volumes
sont ignorés. Les polygones à plus de trois côtés sont triangulés avant le
calcul.

### Calcul et reconstruction

Comme dans le plugin Blender, le travail se fait en deux temps :

- **Calcul** (lent, mis en cache par nœud). L'algorithme ne tourne à nouveau
  que dans quatre cas : un réglage change ; le nombre de points ou la liste
  des triangles de l'entrée change ; on appuie sur *Recompute* ; ou, si
  *Recompute When Points Move* est activé, un point de l'entrée bouge.
- **Reconstruction** (rapide, à chaque cook). La sortie est refaite à partir
  du résultat en cache et de l'entrée **actuelle**. Les positions suivent donc
  une entrée déformée ou animée sans nouveau calcul. Le plugin Blender, lui, ne
  gère pas l'animation.

Le cache vit en mémoire, avec 16 entrées au plus. Il est perdu à la fermeture
de la session : à la réouverture du `.hip`, le calcul est refait au premier
cook. Pour un maillage lourd, place un *File Cache* après le nœud.

### Transfert des données

| Donnée | Règle |
|---|---|
| `P` et attributs de points flottants (Cd, N, pscale…) | moyenne pondérée des points d'entrée de la recette, avec leurs poids barycentriques |
| Attributs de points entiers ou chaînes | valeur du point d'entrée de plus grand poids |
| Attributs de vertex (uv…) | copiés depuis le coin correspondant du triangle d'entrée source |
| Attributs de primitives (`shop_materialpath`, `name`…) | copiés depuis le triangle d'entrée source |
| Attributs de détail | inchangés |
| Groupes de points | appartenance du point d'entrée de plus grand poids |
| Groupes de primitives | appartenance du triangle d'entrée source |
| Attributs tableaux, groupes d'arêtes et de vertex | non transférés |

Les attributs de vertex sont transférés selon la même règle que dans le plugin
Blender. Une UV de sortie est donc la valeur d'un coin d'entrée situé dans la
même cellule de Voronoï, et non une valeur interpolée à la position exacte du
point. Les normales interpolées ne sont pas renormalisées. Ajoute un
*Normal SOP* après le nœud si besoin.

### Paramètres

| Paramètre | Équivalent Blender | Défaut | Effet |
|---|---|---|---|
| Target Points | Target Vertices | 1000 | nombre de points visé (minimum 4). Le résultat peut en compter un peu plus. |
| Uniform Resampling | Uniform Resampling | off | étape 2 ci-dessus |
| Remove Small Parts | Remove Small Parts | on | suppression des petits morceaux à l'étape 6 |
| Isophotic Weight | Isophotic Weight | 0 | métrique de l'étape 3, entre 0 et 1 |
| Recompute | bouton Refresh | — | force un nouveau calcul |
| Info | boîte d'information | — | nombre de points et de triangles, nombre de points d'entrée, temps de calcul, moteur utilisé |
| *Advanced* › Recompute When Points Move | — | off | refait le calcul quand des points bougent, et pas seulement quand la topologie change |
| *Advanced* › Use Native Library | préférence de l'add-on | on | moteur C++ si la bibliothèque se charge, sinon moteur Python |
| *Advanced* › Seed | — | 0 | choix du premier échantillon |
| *Advanced* › Max Flat-Union Iterations | — | 200 | limite de l'étape 4 |
| *Advanced* › Transfer Attributes / Transfer Groups | — | on | active ou coupe le transfert des données |

Le nœud signale aussi le résultat dans ses messages et prévient s'il a dû
utiliser le moteur Python ou s'il a ignoré un attribut.

---

## Installation (Houdini 20.5 / 21)

1. Clone ou télécharge ce dépôt, par exemple dans
   `C:/Houdini/packages/rematching`.
2. Copie `rematching.json` dans le dossier `packages` de tes préférences
   Houdini (par exemple `Documents/houdini21.0/packages/`). Dans ce fichier,
   remplace la valeur de `REMATCHING` par le chemin du dossier de l'étape 1.
3. Lance Houdini, puis affiche l'étagère : **+ › Shelves › ReMatching**.
4. Clique sur **ReMatching Remesh**. À la première utilisation, l'asset est
   écrit dans `otls/rematching_remesh.hda` et installé, puis le nœud est posé
   sur la géométrie sélectionnée. Ensuite, le nœud est aussi disponible dans
   le menu Tab, sous **Polygon › ReMatching Remesh**.

Pour écrire l'asset sans interface : `hython scripts/build_hda.py [sortie.hda]`.
Avec une licence Indie ou Apprentice, l'asset est écrit en `.hdalc` ou en
`.hdanc`. Le bouton **Rebuild Asset** de l'étagère réécrit l'asset, par exemple
après une mise à jour du dépôt.

### Bibliothèque native

Des binaires précompilés sont fournis dans `python/rematching_houdini/lib/` :

- `rematching_native.dll` pour Windows x64, compilée avec MinGW-w64, liée en
  statique, sans autre dépendance que les DLL système ;
- `librematching_native.so` pour Linux x64.

Sous macOS, ou pour recompiler :

```
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build --config Release
```

Le résultat est copié automatiquement dans `python/rematching_houdini/lib/`.
La compilation désactive la contraction FMA et les optimisations
mathématiques agressives, pour rester identique au moteur Python. Sans la
bibliothèque, le moteur Python prend le relais : même résultat, mais plus lent
(Houdini fournit NumPy).

---

## Organisation du dépôt

```
rematching.json                     fichier de package Houdini
python/rematching_houdini/
    core_py.py                      moteur Python/NumPy        ┐
    native.py                       liaison ctypes du moteur C++│ repris du plugin
    engine.py                       choix du moteur            ┘ Blender, inchangés
    lib/                            bibliothèques natives précompilées
    sop.py                          cook du Python SOP : lecture, cache, reconstruction
    transfer.py                     règles de reconstruction (NumPy pur, sans hou)
    hda_builder.py                  construction de l'asset (paramètres, réseau, aide)
    shelf.py                        outils de l'étagère
toolbar/rematching.shelf            étagère « ReMatching »
scripts/build_hda.py                construction de l'asset avec hython
otls/                               emplacement de l'asset généré (ignoré par git)
native/                             sources C++17 et en-tête C (API rm_remesh)
CMakeLists.txt                      compilation de la bibliothèque native
tests/                              tests exécutables sans Houdini
```

## Tests

```
python tests/test_parity.py --quick   # moteur C++ et moteur Python identiques au bit près
python tests/test_sop.py              # logique du SOP avec un faux module hou
```

`test_parity.py` compare les deux moteurs sur des maillages procéduraux, y
compris dégénérés ou non-variétés, pour plusieurs combinaisons de réglages :
168 cas sur 168 sont identiques avec la bibliothèque Linux.

`test_sop.py` vérifie cinq points : la sortie du SOP est égale à celle du
moteur ; les attributs et les groupes sont bien transférés ; la sortie suit
une entrée déformée sans nouveau calcul ; le calcul est refait quand *Recompute
When Points Move* est activé ; une entrée vide donne une erreur claire.

Le faux module `hou` permet de vérifier la logique, pas l'API réelle. Les
tests dans Houdini restent à faire, tout comme l'exécution de la DLL Windows,
qui n'a pas pu être lancée lors de la compilation.

## Licence et crédits

Le code est sous licence MIT (voir `LICENSE`). Le moteur (`core_py.py`,
`native.py`, `engine.py`, `native/`) vient du plugin Blender ReMatching (MIT),
lui-même dérivé de l'implémentation de référence de Filippo Maggioli (MIT).
Leurs licences d'origine sont jointes : `LICENSE.blender-plugin` et
`LICENSE.rematching`.

Pour citer l'algorithme : Maggioli, Baieri, Rodolà, Melzi, *ReMatching:
Low-Resolution Representations for Scalable Shape Correspondence*,
arXiv:2305.09274.

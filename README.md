# G3X charts

FAA approach plates and sectionals for the G3X Touch plugin for X-Plane 12. **For simulation only, not for real navigation.**

In X-Plane, choose **Plugins > G3X Touch > Download charts for this area**. The plugin gets the charts around the aircraft and its flight plan, and newer editions of those you have.

To get them by hand, download files from [Releases](../../releases) and put them, without unpacking, in `X-Plane 12/Custom Data/G3X Charts`. There is one file for the plates of each state and one for each sectional.

The charts are made from the FAA's [digital products](https://www.faa.gov/air_traffic/flight_info/aeronav/digital_products/), which are in the public domain. The FAA has not reviewed or endorsed them. They keep the dates printed on them; plates change every 28 days and sectionals every 56.

## How they are made

The **Charts** workflow looks for a new FAA edition every Thursday and Friday, makes the files and puts them in a release. `catalog.tsv` tells the plugin what there is. To run it by hand, open **Actions > Charts > Run workflow**. The scripts are in `tools`; see the top of each.

GitHub stops scheduled workflows in a repository without activity for 60 days. If that happens, press **Enable workflow** on the same page.

# Databricks notebook -lahde: tarjouslentojen tuonti GitHubista.
# Kopioi solut notebookiin tarjouslentojen_haku tai aja tama tiedosto
# Databricks Git Folderista. Hinnat haetaan ulkona GitHub Actionsissa
# (databricks_vienti.py), koska serverlessista ei paase ulos internetiin.
# Jos raw.githubusercontent.com ei aukea myoskaan, lataa CSV
# workspaceen ja vaihda CSV_POLKU siihen.

# COMMAND ----------
CSV_URL = (
    "https://raw.githubusercontent.com/maurimayra/Flights/main/"
    "data/tarjouslennot.csv"
)
CSV_POLKU = "/tmp/tarjouslennot.csv"

import urllib.request

urllib.request.urlretrieve(CSV_URL, CSV_POLKU)

df = (
    spark.read.option("header", True)
    .option("inferSchema", True)
    .csv(CSV_POLKU)
)
display(df.orderBy("hinta"))

# COMMAND ----------
# Korvaa taulu oikealla datalla. Esimerkkidata poistuu, koska koko
# taulu kirjoitetaan uusiksi ja CSV:ssa on_esimerkkidata=false.
(
    df.write.format("delta")
    .mode("overwrite")
    .option("overwriteSchema", "true")
    .saveAsTable("workspace.default.tarjouslennot")
)

# COMMAND ----------
# MAGIC %sql
# MAGIC SELECT kohde, hinta, lahtopaiva, paluupaiva, lentoyhtio_tai_lahde, linkki
# MAGIC FROM workspace.default.tarjouslennot
# MAGIC ORDER BY hinta
# MAGIC LIMIT 10

# COMMAND ----------
# MAGIC %sql
# MAGIC SELECT kohde, hinta, lahtopaiva, paluupaiva
# MAGIC FROM workspace.default.tarjouslennot
# MAGIC WHERE hinta < 150
# MAGIC ORDER BY hinta

# COMMAND ----------
# MAGIC %sql
# MAGIC SELECT kohde, hinta,
# MAGIC        ROUND((SELECT AVG(hinta) FROM workspace.default.tarjouslennot), 2)
# MAGIC          AS keskihinta
# MAGIC FROM workspace.default.tarjouslennot
# MAGIC WHERE hinta < 0.8 * (SELECT AVG(hinta) FROM workspace.default.tarjouslennot)
# MAGIC ORDER BY hinta

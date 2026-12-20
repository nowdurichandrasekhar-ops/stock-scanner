import importlib.util
from pathlib import Path
spec=importlib.util.spec_from_file_location("fa",Path("src/fundamental_analysis.py"))
fa=importlib.util.module_from_spec(spec); spec.loader.exec_module(fa)
def test_growth():
    assert fa.growth(120,100)==20
    assert fa.growth(100,0) is None
def test_missing_statement_value():
    import pandas as pd
    frame=pd.DataFrame({"2025-03-31":[10]},index=["Total Revenue"])
    assert fa.first_value(frame,["Total Revenue"],"2025-03-31")==10
    assert fa.first_value(frame,["Net Income"],"2025-03-31") is None

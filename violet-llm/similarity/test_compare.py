from pathlib import Path
import tempfile
import unittest
import numpy as np
from compare import compile_gram, matrices, top, nested, partition, svd
from evaluate import fold_in, prepare


class Tests(unittest.TestCase):
    def test_binary_and_weighted_grams(self):
        a=np.array([[1,0,1,1],[0,1,0,0],[1,1,0,0],[0,0,0,0]],np.int32)
        off=np.r_[0,a.sum(axis=1).cumsum()].astype(np.int32)
        rows=np.nonzero(a)[1].astype(np.int32)
        with tempfile.TemporaryDirectory() as tmp:
            c,g=matrices(compile_gram(tmp),off,rows,4)
        np.testing.assert_array_equal(c,a.T@a)
        np.testing.assert_allclose(g,a.T@(a/np.maximum(a.sum(axis=1,keepdims=True),1)))

    def test_alias_substrings(self):
        skip=nested({'고등학교':0,'고교':0,'학교':1,'고교생':2,'학생':3},4)
        self.assertEqual(skip[0].tolist(),[0,1,2])
        self.assertEqual(skip[2].tolist(),[0,2])
        self.assertEqual(skip[3].tolist(),[3])

    def test_ties_and_no_matches(self):
        ids,values=top(np.array([[0.,1.,.5,.5],[0.,0.,0.,0.]]),2)
        self.assertEqual(ids.tolist(),[[1,2],[-1,-1]])
        self.assertEqual(values.tolist(),[[1.,.5],[0.,0.]])

    def test_duplicate_profiles_and_mask(self):
        x=np.tile(np.arange(300,dtype=np.int32),2)
        off=np.arange(0,601,6)
        train,ix=partition(off,x)
        self.assertEqual(train[:50].tolist(),train[50:].tolist())
        self.assertEqual(len(ix)*2,(~train).sum())
        queries=prepare(off,x,ix,[np.array([j]) for j in range(300)],np.full(300,20))
        self.assertTrue(queries)
        for visible,ban,hidden in queries:
            self.assertFalse(set(ban)&set(hidden))
            self.assertEqual(set(visible),set(ban))

    def test_projection(self):
        # A full-rank reconstruction has to reproduce the visible indicator vector.
        g=np.array([[1,.5,0],[.5,1,.2],[0,.2,1]],np.float32)
        e,v,idf,s=svd(g,np.array([4,6,8]),10,3)
        np.testing.assert_allclose(np.linalg.norm(e,axis=1),1,atol=1e-5)
        pred=next(fold_in([(np.array([0,2]),None,None)],v,idf))
        np.testing.assert_allclose(pred,[1,0,1],atol=1e-5)
        self.assertAlmostEqual(s['energy'],1.,places=5)
